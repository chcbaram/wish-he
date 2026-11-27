#!/usr/bin/env python3
"""
장치에 직접 붙어 확인하는 도구 — CLI(CDC) 와 설정 채널(HID) 양쪽.

    python3 tools/dev.py cli "keys info" "keys prof"     CLI 명령을 던진다
    python3 tools/dev.py cli -w 12 "keys noise 10000"   오래 도는 명령은 -w 로 기다린다
    python3 tools/dev.py stat                            진단 통계를 읽는다
    python3 tools/dev.py stat clear                      읽고 0 으로 (깨끗한 창)
    python3 tools/dev.py hw                              하드웨어·펌웨어 제원
    python3 tools/dev.py ver                             지금 올라간 펌웨어 버전
    python3 tools/dev.py burst                           대량 왕복 — 응답 소실 시험

★ 이 도구가 왜 있나.

  "굳는다", "값이 0 이다" 같은 증상은 원인을 안 알려준다. 웹 도구를 통해서만 보면
  펌웨어가 잘못한 것인지 앱이 잘못한 것인지 가를 수가 없어, 짐작으로 고치다 두 번
  빗나갔다.

  직접 붙으면 한 번에 갈린다. 실제로 이렇게 잡았다 —

    · 프로파일 전환 뒤 응답이 사라지던 것
      전환 없이 400 왕복은 멀쩡, 저장이 도는 전환 뒤에는 7번째에서 소실.
      원인은 플래시 쓰기(6ms, 인터럽트 꺼짐) 중 놓친 전송 완료였다

    · 통계가 0 으로 나오던 것
      page 0 과 1 이 같은 데이터를 돌려주는 것을 보고 즉시 알았다.
      한 프레임 32바이트에 값 14개를 담으려다 버퍼를 넘겨 쓰고 있었다

  짐작을 얹기 전에 이걸 먼저 돌릴 것.

필요한 것:  pip3 install pyserial hidapi
"""

import os
import sys
import time

"""
★ 보드는 **PID 로 고른다.** 이름으로 넘겨짚지 않는다.

  포트 이름(/dev/cu.usbmodemXXXXX)은 꽂는 순서와 재열거마다 바뀐다 — 오늘 하루에도
  00011 -> 3 -> 00015 로 세 번 바뀌었다. 박아 두면 엉뚱한 보드에 붙는데, 그 보드에
  `reset boot` 이라도 보내면 남의 키보드를 부트로더에 처박는다.

  두 대 이상 꽂고 쓰므로 기본값만으로는 부족하다. 환경변수로 고른다 —

      WISH_PID=0x5305 python3 tools/he_test.py      wish61-he 에 시험
      python3 tools/he_test.py                      기본 wish60-he
"""
VID = 0x0483
PID = int(os.environ.get("WISH_PID", "0x5304"), 0)
USAGE_CFG = 0xFF60          # VIA 설정 채널


def find_port():
    """VID/PID 로 CDC 포트를 찾는다. 못 찾으면 무엇이 붙어 있는지 알려주고 멈춘다."""
    import serial.tools.list_ports as lp

    for p in lp.comports():
        if p.vid == VID and p.pid == PID:
            return p.device
    have = ", ".join("%04x:%04x" % (p.vid, p.pid) for p in lp.comports() if p.vid) or "없음"
    sys.exit("[E_] %04x:%04x 를 못 찾았다. 붙어 있는 것: %s" % (VID, PID, have))


PORT = find_port()


"""
★ 한 장치에 두 도구가 동시에 붙으면 안 된다.

  `keys inject` 로 값을 갈아 끼우는 도중에 다른 프로세스가 또 주입하면 결과가
  뒤섞인다. 2026-08-29 에 시험이 도는 중에 측정 스크립트를 띄워서 실패 5건을
  만들었다 — 전부 가짜였다. **조심해서 될 일이 아니라 도구가 막아야 한다.**

  잠금은 보드마다 따로 건다 (PID 별). 두 보드를 동시에 시험하는 것은 괜찮다.
"""
_LOCK = None


def lock(what="도구"):
    """이 보드를 독점한다. 이미 누가 쓰고 있으면 누군지 알려주고 멈춘다."""
    global _LOCK
    import fcntl
    import tempfile

    path = "%s/wish-%04x.lock" % (tempfile.gettempdir(), PID)
    _LOCK = open(path, "w")
    try:
        fcntl.flock(_LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        prev = ""
        try:
            prev = open(path).read().strip()
        except OSError:
            pass
        sys.exit("[E_] %04x:%04x 를 이미 다른 도구가 쓰고 있다%s\n"
                 "     끝나기를 기다리거나 그쪽을 멈출 것 — 같이 붙으면 결과가 섞인다"
                 % (VID, PID, (" (%s)" % prev) if prev else ""))
    _LOCK.write("%s pid=%d" % (what, os.getpid()))
    _LOCK.flush()


# ── CLI (CDC) ────────────────────────────────────────────────────────────

def cli(cmds, wait=1.2):
    """
    CLI 명령을 던지고 출력을 회수한다.

    ★ 오래 도는 명령은 wait 를 늘려야 한다. `keys noise 10000` 처럼 장치가 10초
      동안 재는 명령을 기본 1.2초만 기다리면 **출력이 잘린 채로 돌아온다** —
      아무것도 안 나온 것처럼 보여서 명령이 실패한 줄 알게 된다.
    """
    for c, out in cli_get(cmds, wait):
        print(f"$ {c}")
        print(out)
        print("-" * 60)


def cli_get(cmds, wait=1.2):
    """
    같은 일을 하되 출력을 돌려준다 — 다른 도구가 파싱해 쓰라고 둔다.

    한 번 열고 여러 명령을 던진다. 포트를 명령마다 여닫으면 그때마다 0.3초를
    버리고, CDC 재열거가 끼면 첫 출력을 통째로 놓친다.
    """
    import serial

    # 쓰기에도 시한을 둔다 — 멎은 장치는 CDC 가 안 받아서 write() 가 영원히 선다
    s = serial.Serial(PORT, 115200, timeout=0.4, write_timeout=2)
    time.sleep(0.3)
    s.reset_input_buffer()

    out = []
    for c in cmds:
        s.write((c + "\r\n").encode())
        time.sleep(wait)
        out.append((c, s.read(200000).decode("utf-8", "replace").strip()))
    s.close()
    return out


# ── 설정 채널 (HID) ──────────────────────────────────────────────────────

def _open():
    import hid

    paths = [d["path"] for d in hid.enumerate(VID, PID)
             if d.get("usage_page") == USAGE_CFG]
    if not paths:
        sys.exit("[E_] 0xFF60 인터페이스를 못 찾았다 — 장치가 붙어 있나?")

    h = hid.device()
    h.open_path(paths[0])
    h.set_nonblocking(0)
    return h


def _cmd(h, data, timeout=1500):
    """한 번 왕복. 응답이 없으면 None — 그 자체가 정보다."""
    h.write([0x00] + data + [0] * (32 - len(data)))
    t0 = time.time()
    r = h.read(32, timeout_ms=timeout)
    return r, (time.time() - t0) * 1000


def _s(r, a, b):
    return bytes(x for x in r[a:b] if x).decode("ascii", "replace")


def _u32(r, off, i):
    o = off + i * 4
    return r[o] | r[o + 1] << 8 | r[o + 2] << 16 | r[o + 3] << 24


def ver():
    h = _open()
    r, _ = _cmd(h, [0xC0])
    print(f"보드 {_s(r, 1, 16)}   버전 {_s(r, 16, 32)}")
    h.close()


def stat(clear=False):
    """
    진단 통계. 한 프레임이 32바이트라 페이지로 나눠 온다 — 페이지당 LE32 일곱 개.

    clear 를 주면 읽고 나서 0 으로 되돌린다. **깨끗한 창**을 잡을 때 쓴다 —
    누적값만 보면 "언제부터의 수치인가" 를 못 가려 시간당 빈도를 못 낸다.
    """
    names = ["scan_us", "scan_max", "scan_over", "scan_cnt", "timeout",
             "cal_ms", "calibrated", "task_us", "task_max", "task_avg",
             "task_over", "task_cnt", "rgb_max", "rgb_avg"]
    h = _open()
    v = []
    for page in (0, 1):
        r, _ = _cmd(h, [0xC9, 1 if clear else 0, page])
        v += [_u32(r, 4, i) for i in range(7)]
    for n, x in zip(names, v):
        print(f"  {n:12s} {x:,}")
    if clear:
        print("  (0 으로 되돌렸다)")
    h.close()


def hw():
    names = ["clock", "fw_size", "app_begin", "app_size", "eeprom",
             "cal_addr", "set_addr", "keys", "rows", "cols", "layers", "leds"]
    h = _open()
    v = []
    for page in (0, 1):
        r, _ = _cmd(h, [0xCA, 0, page])
        v += [_u32(r, 4, i) for i in range(7)]
    for n, x in zip(names, v):
        hexed = f"  (0x{x:X})" if ("addr" in n or "begin" in n) else ""
        print(f"  {n:10s} {x:,}{hexed}")
    print("  mcu       ", _s(_cmd(h, [0xCA, 0, 2])[0], 4, 32))
    print("  author    ", _s(_cmd(h, [0xCA, 0, 3])[0], 4, 32))
    h.close()


def burst():
    """
    프로파일을 옮겨 가며 대량으로 왕복한다 — 응답이 사라지는지 보는 시험.

    ★ 전환 직후가 위험하다. 전환은 플래시에 "지금 몇 번" 을 남기고, 그 6ms 동안
      인터럽트가 꺼져 있다. 그때 전송 완료를 놓치면 응답 하나가 조용히 사라진다.

    ★ 시험 전 프로파일로 되돌려 놓는다.

      전환이 플래시에 남으므로 그냥 끝내면 **사용자가 쓰던 프로파일이 4번으로
      바뀐 채 남는다.** 시험 도구가 조용히 설정을 갈아 놓으면, 다음에 키보드를
      칠 때 감이 달라져도 원인을 짚을 수가 없다. 실제로 그렇게 남긴 적이 있다.
    """
    h = _open()
    fails = 0

    r, _ = _cmd(h, [0xC8, 0])                 # 상태만 — 지금 몇 번인가
    orig = r[2] if r else None
    print(f"시험 전 프로파일 : {orig + 1 if orig is not None else '?'}")

    for p in range(4):
        r, dt = _cmd(h, [0xC8, 1, p])
        print(f"\n프로파일 {p + 1} 전환 : {'OK' if r else 'TIMEOUT'} {dt:.0f} ms")

        n = 0
        for i in range(64):                       # 키 설정
            r, _ = _cmd(h, [0xC5, 0x00, i])
            if not r:
                fails += 1
                print(f"   !! 키 {i} 응답 없음")
                break
            n += 1
        for off in range(0, 1024, 28):            # 키맵 8레이어
            r, _ = _cmd(h, [0x12, (off >> 8) & 0xFF, off & 0xFF, 28])
            if not r:
                fails += 1
                print(f"   !! 키맵 off {off} 응답 없음")
                break
            n += 1
        print(f"   왕복 {n} 회 완료")

    print(f"\n실패 {fails}건" + ("  ← 정상" if fails == 0 else "  ← 파고들 것"))

    if orig is not None:
        r, _ = _cmd(h, [0xC8, 1, orig])
        now = r[2] if r else None
        ok = (now == orig)
        print(f"프로파일 복원   : {orig + 1} 번  {'OK' if ok else '[E_] 실패 — 손으로 되돌릴 것'}")
    else:
        print("[E_] 시험 전 프로파일을 못 읽어 복원하지 못했다 — 손으로 되돌릴 것")

    h.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)

    what = sys.argv[1]
    if what == "cli":
        rest = sys.argv[2:]
        wait = 1.2
        if len(rest) >= 2 and rest[0] == "-w":
            wait = float(rest[1])
            rest = rest[2:]
        cli(rest or ["keys info"], wait)
    elif what == "stat":
        stat("clear" in sys.argv[2:])
    elif what == "hw":
        hw()
    elif what == "ver":
        ver()
    elif what == "burst":
        burst()
    else:
        sys.exit(__doc__)
