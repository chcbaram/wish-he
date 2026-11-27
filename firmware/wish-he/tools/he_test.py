#!/usr/bin/env python3
"""
단계별 기능 시험 — 고친 것이 다시 깨지지 않는지 본다.

    python3 tools/he_test.py              전부
    python3 tools/he_test.py drift perf   무리만 골라서
    python3 tools/he_test.py -v           장치 출력까지

★ 왜 있나.

  성능 비교(`qmk info` / `keys time`)는 "느려졌나" 만 본다. **오입력과 키씹힘은
  느려지지 않아도 난다.** 실제로 기준값 드리프트가 얕은 설정에서 키를 저절로 떼던
  버그가 성능 지표에는 한 글자도 안 나타났다.

  그리고 손으로 재현하면 그때뿐이다. 고칠 때 한 번 확인하고 잊어버리면, 반년 뒤
  상수 하나를 만졌을 때 조용히 되살아난다. **재현 절차를 코드로 굳혀 둔다.**

★ `keys inject` 가 있어서 가능하다.

  실제 키를 안 누르고 값을 갈아 끼우므로 사람 손이 필요 없다. 한 스캔짜리 글리치,
  정확한 깊이 유지 — 손가락으로는 하나도 못 만드는 조건이다.

★ 상태를 반드시 되돌린다.

  시험이 설정을 바꾸므로 끝나면 원래대로 놓는다. 안 그러면 사용자가 쓰던 입력지점이
  조용히 바뀐 채로 남아, 다음에 칠 때 감이 달라져도 원인을 못 짚는다.
  (`dev.py burst` 가 프로파일을 4번에 남겨 두고 끝나던 것과 같은 잘못이다.)

★ 아직 안 고친 것은 xfail 로 둔다.

  늘 빨간 검사는 아무도 안 본다. 알려진 문제는 "알려진 대로 재현됨" 이 통과이고,
  **재현이 안 되면 그때 알려 준다** — 고쳐졌거나, 조건이 바뀐 것이다.

필요한 것:  pyserial (dev.py 와 같다).  장치가 붙어 있어야 한다.
"""

import os
import re
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import dev

VERBOSE = False

"""
시험에 쓸 셀.

★ **모디파이어가 아닌 보통 키여야 한다.** 모디파이어는 NKRO 리포트의 키 배열이
  아니라 mods 바이트로 들어가므로, 호스트 도달을 키 배열에서 확인하는 시험(A5·A6)이
  "누름이 호스트에 안 갔다" 로 헛짚는다.

★ **보드마다 다르다.** 같은 (0,0) 이 wish60-he 에서는 X 지만 wish61-he 에서는
  RCtrl 이다. 2026-08-29 에 이것으로 두 항목이 실패했다 — 펌웨어가 아니라 시험의
  전제가 보드에 묶여 있었다.

      WISH_CELL=6,3 python3 tools/he_test.py     그 보드의 보통 키를 지정한다

★ 열 수도 보드마다 다르다. 키별 설정(0xC5)의 번호는 `스텝 x 열 수 + 열` 인데 wish40-he
  는 6열이다. 8 로 박아 두면 엉뚱한 키의 설정을 읽고 쓴다.
"""
#   PID      (스텝, 열, 열 수)   시험 칸 — 오른쪽 이웃 칸도 보통 키여야 한다
_BOARD = {
    0x5304: (0, 0, 8),           # wish60-he-7u 의 X 키
    0x5305: (6, 3, 8),           # wish61-he 의 A 키 (s0/ch0 은 RCtrl 이라 못 쓴다)
    0x5307: (5, 1, 6),           # wish40-he 의 E 키 (이웃 s5/ch2 = T)
}
CELL_ST, CELL_CH, COLS = _BOARD.get(int(os.environ.get("WISH_PID", "0x5304"), 0),
                                    _BOARD[0x5304])
_cell = os.environ.get("WISH_CELL")
if _cell:
    CELL_ST, CELL_CH = (int(x) for x in _cell.split(","))
DRIFT_TICK_MS    = 512           # keys.c 의 KEYS_DRIFT_MS
DRIFT_STEP       = 3             # KEYS_DRIFT_STEP
DRIFT_BAND       = 150           # KEYS_DRIFT_BAND
LATCH_JUMP       = 93            # KEYS_LATCH_JUMP


# ── 장치 말 걸기 ─────────────────────────────────────────────────────────

def say(*cmds, wait=1.2):
    out = dev.cli_get(list(cmds), wait)
    if VERBOSE:
        for c, o in out:
            print(f"      $ {c}\n      " + o.replace("\n", "\n      "))
    return "\n".join(o for _, o in out)


def depth():
    """주입 중인 셀의 지금 깊이와 눌림 여부."""
    m = re.search(r"s%d/ch%d\s+raw\s+(-?\d+)\s+->\s+깊이\s+(-?\d+)\s+카운트(\s+\[눌림\])?"
                  % (CELL_ST, CELL_CH), say("keys inject"))
    if not m:
        return None, None
    return int(m.group(2)), (m.group(3) is not None)


def counters():
    m = re.search(r"latch (\d+),\s+drift 위 (\d+) / 아래 (\d+)", say("keys info"))
    return tuple(int(x) for x in m.groups()) if m else (None, None, None)


def cfg_um():
    o = say("keys cfg")
    p = re.search(r"press\s+:\s+(\d+)\.(\d+) mm", o)
    r = re.search(r"release\s+:\s+(\d+)\.(\d+) mm", o)
    return (int(p.group(1)) * 100 + int(p.group(2)),
            int(r.group(1)) * 100 + int(r.group(2)))


# ── 시험 틀 ──────────────────────────────────────────────────────────────

TESTS = []


def test(group, name, xfail=False):
    def deco(fn):
        TESTS.append((group, name, fn, xfail))
        return fn
    return deco


# ── 1. 연결 · 기본 상태 ──────────────────────────────────────────────────

@test("link", "장치가 붙고 보정돼 있다")
def t_link():
    o = say("keys info")
    if "keys init   : 1" not in o:
        return "keysInit 이 실패한 상태다"
    if "calibrated  : 1" not in o:
        return "보정이 안 됐다 — 이 상태에서는 판정이 아예 안 돈다"
    return None


@test("link", "ADC 타임아웃이 없다")
def t_timeout():
    m = re.search(r"timeout\s+:\s+(\d+)", say("keys info"))
    n = int(m.group(1))
    # 타임아웃이 나면 그 스텝의 pressed[] 가 직전 값으로 얼어붙는다 — 눌린 채 굳는다
    return None if n == 0 else f"timeout {n} 회 — 눌린 채 굳었을 수 있다"


# ── 2. 주입 자체 ─────────────────────────────────────────────────────────

@test("inject", "주입이 판정까지 간다")
def t_inject():
    say("keys inject %d %d d 150" % (CELL_ST, CELL_CH))
    d, pressed = depth()
    if d is None:
        return "주입 셀이 안 보인다"
    if not pressed:
        return f"깊이 {d} 인데 눌림으로 안 잡힌다"
    say("keys inject off")
    return None


@test("inject", "주입을 끄면 원래대로 돌아온다")
def t_inject_off():
    say("keys inject %d %d d 150" % (CELL_ST, CELL_CH), "keys inject off")
    if "주입 중인 셀 없다" not in say("keys inject"):
        return "해제했는데 셀이 남아 있다"
    return None


# ── 3. 기준값 드리프트 ───────────────────────────────────────────────────

@test("drift", "눌린 키의 기준값은 안 내려간다 (A1)")
def t_drift_hold():
    """
    고치기 전에는 입력지점 0.30mm 에서 깊이가 116 -> 14 로 줄며 18초에 저절로
    해제됐다. 주입값은 한 번도 안 바뀌었으니 손가락은 그대로였던 셈이다.
    """
    say("keys cfg press 30", "keys cfg release 20")
    say("keys inject %d %d d 40" % (CELL_ST, CELL_CH))

    d0, p0 = depth()
    if d0 is None or not p0:
        return f"시작부터 안 눌렸다 (깊이 {d0})"
    if d0 >= DRIFT_BAND:
        return f"깊이 {d0} 가 밴드({DRIFT_BAND}) 밖이라 시험이 안 된다"

    time.sleep(8)                       # 16 틱 = 최대 48 카운트가 움직일 시간
    d1, p1 = depth()

    if not p1:
        return f"8초 만에 저절로 떼졌다 ({d0} -> {d1})"
    if abs(d1 - d0) > DRIFT_STEP:
        return f"눌린 채로 기준값이 움직였다 ({d0} -> {d1})"
    return None


@test("drift", "안 눌린 셀의 드리프트는 계속 돈다")
def t_drift_alive():
    """A1 을 고치면서 드리프트를 통째로 죽이지 않았는지 본다."""
    _, up0, dn0 = counters()
    time.sleep(4)
    _, up1, dn1 = counters()

    if up1 == up0 and dn1 == dn0:
        return "드리프트가 아예 안 돈다 — 온도 추종이 죽었다"
    if dn1 == dn0:
        return "하향 드리프트만 안 돈다"
    return None


# ── 3-b. 문턱 방어 ───────────────────────────────────────────────────────

KEYCFG_OFF = 3          # hid_if.h 의 HID_KEYCFG_OFF
KEYCFG_LEN = 14         # HID_KEYCFG_LEN


def keycfg(idx, vals=None):
    """키별 설정을 웹앱과 같은 길(0xC5)로 읽고 쓴다."""
    h = dev._open()
    try:
        if vals is not None:
            dev._cmd(h, [0xC5, 0x01, idx] + list(vals))
            time.sleep(0.3)
        r, _ = dev._cmd(h, [0xC5, 0x00, idx])
        return list(r[KEYCFG_OFF:KEYCFG_OFF + KEYCFG_LEN])
    finally:
        h.close()


@test("guard", "해제지점 0 을 쏴도 키가 떨어진다 (A3)")
def t_release_zero():
    """
    ★ 웹앱이 쓰는 길에는 방어가 없었다.

      전역 setter 는 0 을 막는데 키별 명령(0xC5)은 안 막았고, press_um 이 0 이면
      순서 보정까지 건너뛰어져 t->release 가 0 으로 남았다. d 는 0 미만으로 안
      내려가므로 `d < 0` 이 영원히 거짓 — 손을 다 떼도 안 떨어졌다.
    """
    idx = CELL_ST * COLS + CELL_CH
    orig = keycfg(idx)

    try:
        bad = list(orig)
        bad[0] = bad[1] = 0            # press_um  = 0
        bad[2] = bad[3] = 0            # release_um = 0
        keycfg(idx, bad)

        say("keys inject %d %d d 150" % (CELL_ST, CELL_CH))
        d, pressed = depth()
        if not pressed:
            return f"누름부터 안 잡힌다 (깊이 {d})"

        say("keys inject %d %d d 0" % (CELL_ST, CELL_CH))
        time.sleep(0.5)
        d, pressed = depth()
        if pressed:
            return f"손을 뗐는데(깊이 {d}) 안 떨어진다 — 해제지점이 0 이다"
        return None
    finally:
        # ★ 순서가 중요하다 — 설정을 먼저 되돌리고 주입을 나중에 끈다.
        #
        #   반대로 하면 그 사이 몇 초 동안 **해제지점이 0 인 채로 리포트가 살아난다.**
        #   주입 중에는 keysIsReportEnabled() 가 막아 주지만 끄는 순간 풀린다.
        #   실제로 이 순서 때문에 스턱 키가 호스트로 새어 나갔다.
        keycfg(idx, orig)
        say("keys inject off")


# ── 3-c. 호스트가 보는 것 ────────────────────────────────────────────────

def held():
    """호스트가 지금 눌린 것으로 아는 키 (NKRO 리포트). 없으면 빈 목록."""
    o = say("qmk held")
    m = re.search(r"눌린 키 : (.*?)\((\d+) 개\)", o)
    if not m:
        return []                       # 아직 리포트가 안 실렸다 = 아무것도 없다
    return [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{2})", m.group(1))]


def hid():
    return dev._open()


def profile(h, n=None):
    r, _ = dev._cmd(h, [0xC8, 1, n] if n is not None else [0xC8, 0])
    return r[2]


def keycode(h, layer, row, col, kc=None):
    if kc is not None:
        dev._cmd(h, [0x05, layer, row, col, (kc >> 8) & 0xFF, kc & 0xFF])
        time.sleep(0.2)
    r, _ = dev._cmd(h, [0x04, layer, row, col])
    return (r[4] << 8) | r[5]


def cell_of(h, kc, layer=0):
    """키코드가 어느 셀에 있나 — 장치의 키맵에서 찾는다.

    ★ 셀 번호를 박으면 안 된다. 같은 (0,0) 이 wish60-he 에서는 X 지만 wish61-he
      에서는 RCtrl 이다. 시험이 "X 를 누른다" 를 뜻한다면 **그 보드에서 X 인 셀**을
      찾아야 한다.
    """
    for r in range(8):
        for c in range(8):
            if keycode(h, layer, r, c) == kc:
                return r, c
    return None


@test("host", "프로파일을 바꿔도 눌린 키가 안 남는다 (A5)")
def t_prof_stuck():
    """
    ★ 매트릭스가 아니라 **호스트가 보는 것**을 봐야 잡힌다.

      QMK 는 뗄 때 키코드를 (레이어,행,열)로 다시 읽는데, 프로파일마다 키맵이
      따로라 같은 자리가 새 프로파일에서는 다른 키코드다. 해제는 새 키코드로
      나가고 **원래 키는 아무도 안 떼서 호스트에 영원히 남는다.**

      재현하려면 두 프로파일의 그 자리 키코드가 달라야 한다.
    """
    h = hid()
    p0 = profile(h)
    other = 1 if p0 != 1 else 0
    orig = None

    try:
        profile(h, other); time.sleep(0.5)
        orig = keycode(h, 0, CELL_ST, CELL_CH)
        mine = keycode(h, 0, CELL_ST, CELL_CH, 0x001D if orig != 0x001D else 0x001B)
        profile(h, p0); time.sleep(0.5)

        if mine == keycode(h, 0, CELL_ST, CELL_CH):
            return "두 프로파일의 키코드가 같아 시험이 안 된다"

        say("keys inject live on")
        say("keys inject %d %d d 150" % (CELL_ST, CELL_CH))
        time.sleep(0.6)
        if not held():
            return "누름이 호스트에 안 갔다"

        profile(h, other); time.sleep(0.8)
        say("keys inject off")
        time.sleep(0.8)

        k = held()
        if k:
            return f"손을 뗐는데 호스트에 남아 있다 — {['0x%02X' % x for x in k]}"
        return None
    finally:
        say("keys inject off", "keys inject live off")
        if orig is not None:
            profile(h, other); time.sleep(0.5)
            keycode(h, 0, CELL_ST, CELL_CH, orig)
        profile(h, p0); time.sleep(0.5)
        h.close()


@test("host", "LT(n, Caps) 를 탭해도 키보드가 안 멎는다")
def t_lt_caps_tap():
    """
    ★ 탭의 Caps 만 QMK 가 80ms 를 기다린다 (TAP_HOLD_CAPS_DELAY).

      그 wait_ms() 가 메인 루프를 돌리다 keyboard_task() 를 다시 불렀다. 안쪽이
      같은 뗌을 또 처리해 또 기다리고, 끝없이 겹쳐 스택이 넘쳤다 — CLI 도 안
      받는다. 홀드는 안 기다려서 멀쩡했다. docs/issues/901.

    ★ 탭은 `keys lat run` 으로 장치 안에서 만든다.

      CLI 로 누름과 뗌을 따로 보내면 그 사이가 왕복 시간에 따라 200ms(TAPPING_TERM)
      를 넘나들어 **탭이 홀드가 된다** — 그러면 기다림이 없어 안 고친 펌웨어도
      통과한다. 실제로 그렇게 헛통과했다. lat run 은 50~150ms 로 누른다. 그 명령이
      s0/ch0 만 두드리므로 그 칸의 키코드를 바꾼다.

      탭이 정말 기다렸는지는 "루프 한 바퀴 20ms 초과" 횟수로 본다 — 탭 수와 같아야
      한다. 살아 있기만 하고 기다림이 0 이면 시험이 아무것도 안 한 것이다.

    ★ 호스트로 Caps 가 실제로 나간다 — QMK 까지 가야 재현되므로 live 로 주입한다.
      짝수 번 탭해 원래대로 돌린다. 멎은 채로 끝나면 Caps Lock 이 켜져 있을 수 있다.
    """
    h = hid()
    LT1_CAPS = 0x4139                   # LT(1, KC_CAPS)
    TAPS = 2
    orig = keycode(h, 0, 0, 0)
    hung = False

    try:
        if keycode(h, 0, 0, 0, LT1_CAPS) != LT1_CAPS:
            return "키코드를 못 바꿨다"

        say("qmk reset", "keys inject live on")
        say("keys lat run %d 100" % TAPS)
        time.sleep(1.5)
        try:
            o = say("qmk info")
        except Exception:               # 멎은 장치는 쓰기 시한에 걸린다 (dev.cli_get)
            o = ""
        m = re.search(r"20000us 초과 (\d+)", o)
        if not m:
            hung = True
            return (f"탭 뒤 CLI 가 답하지 않는다 — 멎었다. 다시 꽂고 셀 (0,0) 키코드를 "
                    f"0x{orig:04X} 로 되돌릴 것. Caps Lock 도 확인")
        if int(m.group(1)) != TAPS:
            return f"탭 {TAPS} 번에 80ms 기다림이 {m.group(1)} 번 — 탭이 아니라 홀드로 갔다"
        if held():
            return f"호스트에 남은 키 — {['0x%02X' % x for x in held()]}"
        return None
    finally:
        # 멎었으면 되돌릴 길이 없다 — 여기서 또 기다리면 시험 전체가 선다
        if not hung:
            say("keys inject off", "keys inject live off")
            keycode(h, 0, 0, 0, orig)
        h.close()


def stat_clear(h):
    """진단 카운터를 0 으로. 0xC9 의 CLEAR 플래그."""
    for page in (0, 1):
        dev._cmd(h, [0xC9, 1, page])
    time.sleep(0.2)


def via_set(h, ch, vid, *data):
    dev._cmd(h, [0x07, ch, vid] + list(data))
    time.sleep(0.25)


@test("host", "SOCD 를 꺼도 억눌린 키가 살아난다 (A6)")
def t_socd_restore():
    """
    ★ 억제는 리포트를 한 번 고치는 일이다.

      되살리는 것은 상대 키를 뗄 때뿐인데, SOCD 를 끄면서 눌림 기억을 지워 버리면
      그 조건이 영영 거짓이 되어 **손은 누르고 있는데 호스트에는 없는** 상태가 된다.

      X 를 누르고 W 를 눌러 X 가 억눌린 상태에서 SOCD 를 끄고 W 만 떼면, 고치기
      전에는 호스트에 아무 키도 안 남았다.
    """
    CH_SOCD_A = 10          # via_port.c 의 id_ch_socd_a
    V_EN, V_K1, V_K2 = 1, 2, 3
    KC_X, KC_W = 0x001B, 0x001A

    h = hid()
    try:
        cx, cw = cell_of(h, KC_X), cell_of(h, KC_W)
        if not cx or not cw:
            return "이 보드의 키맵에 X 나 W 가 없다"

        via_set(h, CH_SOCD_A, V_K1, KC_X >> 8, KC_X & 0xFF)
        via_set(h, CH_SOCD_A, V_K2, KC_W >> 8, KC_W & 0xFF)
        via_set(h, CH_SOCD_A, V_EN, 1)

        say("keys inject live on")
        say("keys inject %d %d d 150" % cx); time.sleep(0.6)
        if KC_X not in held():
            return "X 누름이 호스트에 안 갔다"

        say("keys inject %d %d d 150" % cw); time.sleep(0.6)
        k = held()
        if KC_X in k or KC_W not in k:
            return f"SOCD 억제가 안 됐다 — {['0x%02X' % x for x in k]}"

        via_set(h, CH_SOCD_A, V_EN, 0)      # 끈다
        time.sleep(0.6)
        say("keys inject %d %d d 0" % cw)    # W 만 뗀다
        time.sleep(0.8)

        k = held()
        if KC_X not in k:
            return f"X 를 누르고 있는데 호스트에 없다 — {['0x%02X' % x for x in k]}"
        if KC_W in k:
            return "뗀 W 가 남아 있다"
        return None
    finally:
        via_set(h, CH_SOCD_A, V_EN, 0)
        via_set(h, CH_SOCD_A, V_K1, 0, 0)
        via_set(h, CH_SOCD_A, V_K2, 0, 0)
        say("keys inject off", "keys inject live off")
        h.close()


# ── 3-d. 래피드 트리거 ───────────────────────────────────────────────────

def press_state():
    """주입 셀의 (눌림, 깊이). 주입 중이 아니면 (None, None)."""
    d, p = depth()
    return p, d


def step(um):
    say("keys inject %d %d d %d" % (CELL_ST, CELL_CH, um))
    time.sleep(0.4)
    return press_state()


def rt_setup(press_um, release_um, rt_press_um, rt_release_um):
    say("keys cfg press %d" % press_um, "keys cfg release %d" % release_um)
    say("keys rt on",
        "keys rt press %d" % rt_press_um,
        "keys rt release %d" % rt_release_um)


def rt_restore():
    say("keys inject off", "keys rt off", "keys rt press 50", "keys rt release 50")


@test("rt", "RT 가 스트로크 안에서 반복해 산다")
def t_rt_repeat():
    """
    ★ 이동폭이 그 **구역**의 문턱을 넘어야 한다.

      RT 문턱은 깊이 구역마다 다르고 구역 **한가운데** 값으로 굽는다. 그래서 얕은
      쪽에서는 같은 mm 가 카운트로 덜 나온다 — 폭을 빠듯하게 잡으면 시험이 헛돈다.
      실제로 여기서 세 번 헛짚었다. 넉넉히 잡는다.
    """
    try:
        rt_setup(100, 50, 20, 20)
        want = [True, False, True, False, True]
        got  = []
        for um in (200, 170, 200, 170, 200):
            p, _ = step(um)
            got.append(p)
        if got != want:
            return f"왕복이 안 맞는다 — {['눌림' if x else '떼짐' for x in got]}"
        return None
    finally:
        rt_restore()


@test("rt", "해제지점을 올려도 RT 재입력이 산다 (B4)")
def t_rt_arm_release():
    """
    ★ `rt_arm` 을 푸는 기준에 **사용자 설정을 끌어들이면 안 된다.**

      예전에는 `d < t->release` 로 판정했다. RT 해제가 난 자리가 해제지점보다
      얕으면 같은 스캔에 RT 가 풀려, 절대 입력지점까지 눌러야만 다시 살아났다.
      해제지점 0.50mm(기본)에서는 아슬아슬하게 살고 0.80mm 에서는 죽었다 —
      사용자 눈에는 "가끔 리셋이 안 먹는다" 로만 보인다.

    ★ **깊이를 RT 구간 안으로 옮겼다** (#2-B 를 고치면서, 2026-09-18).

      RT 가 사는 구간의 위 경계가 이제 입력지점이라(`t->rt_arm_lo`), 예전처럼
      0.68mm — 입력지점 1.00mm 보다 얕은 자리 — 에서 재입력을 기대할 수 없다.
      거기서는 규약상 RT 가 죽어 있는 것이 맞다.

      ★ 그래서 **옛 버그 자체는 이 시험이 더는 못 잡는다.** 옛 기준(해제지점
        0.80mm)은 새 기준(입력지점 0.95mm)보다 늘 얕아서, 새 규약을 통과하는 손
        놀림은 옛 규칙도 자동으로 통과한다. 구조적으로 닿을 수 없게 됐다 —
        시험이 약해진 것이 아니라 그 자리가 없어졌다.

      남은 것은 여전히 값지다 — **해제지점을 올려도 RT 구간 안에서는 RT 가 산다.**
      해제지점이 RT 를 갉아먹지 않는다는 보장이 그대로다.
    """
    try:
        rt_setup(100, 80, 10, 20)          # 해제지점을 올린 설정
        if not step(200)[0]:
            return "누름이 안 잡힌다"
        if step(120)[0]:
            return "RT 해제가 안 났다 — 이동폭이 구역 문턱보다 작다"

        """
        ★ 되눌림을 **넉넉히** 준다. 형제 시험(`RT 가 스트로크 안에서 반복해 산다`)에
          적어 둔 것과 같은 이유다 — RT 문턱은 깊이 구역 한가운데 값으로 굽히므로
          같은 mm 가 구역에 따라 카운트로 다르게 나온다. 0.40mm 면 0.10mm 문턱에
          여유가 넉넉하다.
        """
        p, d = step(160)
        if not p:
            return f"RT 재입력이 안 산다 (깊이 {d}) — 해제지점 때문에 RT 가 죽었다"
        return None
    finally:
        rt_restore()


@test("rt", "연속 RT 에서 얕은 자리의 재입력이 유지된다 (#2-A)")
def t_rt_cont_shallow_hold():
    """
    ★ 절대 해제가 RT 가 세운 눌림을 다음 스캔에 도로 지우던 것.

      입력 2.45mm / 해제 2.40mm 처럼 행정의 거의 전부가 해제지점 위인 설정에서,
      RT 재입력이 해제지점보다 얕은 곳에서 걸리면 바로 다음 스캔에 절대 해제가
      뗐다. 눌림이 한 바퀴(26us)만 서 있다 떨어져 호스트에는 1~3ms 짜리 유령
      입력으로 보인다 (이슈 #2 원인 A).

    ★ **연속 RT 로 잰다.** 비연속에서는 #2-B 를 고친 뒤로 이 자리에 닿을 수가
      없다 — RT 가 입력지점 위에서 아예 안 살기 때문이다. 연속 RT 는 전 행정에서
      RT 가 사는 것이 그 기능이라 거기서만 두 규칙이 마주친다.

    ★ 주입은 깊이를 가만히 붙잡아 주므로 스캔 단위 타이밍을 맞출 필요가 없다.
      안 고친 펌웨어에서는 **검사가 들여다볼 때 이미 떼져 있다.**
    """
    try:
        rt_setup(245, 240, 10, 20)         # 입력 2.45 / 해제 2.40 / 재입력 0.10
        say("keys rt cont on")
        if not step(300)[0]:
            return "끝까지 눌렀는데 안 잡힌다"
        if step(30)[0]:
            return "0.30mm 까지 올렸는데 RT 해제가 안 났다"
        p, d = step(70)                    # 재입력 거리 이상 다시 누른다
        if not p:
            return f"재입력이 유지되지 않는다 (깊이 {d}) — 절대 해제가 RT 를 덮었다"
        return None
    finally:
        say("keys rt cont off")            # 설정을 먼저, 주입은 rt_restore 가 끈다
        rt_restore()


@test("rt", "비연속 RT 는 입력지점 위에서 안 걸린다 (#2-B)")
def t_rt_arm_window():
    """
    ★ 연속 RT 를 껐는데 켠 것처럼 굴던 것 (이슈 #2 원인 B).

      예전에는 `rt_arm` 을 **쉬는 자리**에서만 풀었다. 그래서 한 번 입력지점을
      넘고 나면 손을 완전히 뗄 때까지 전 행정에서 RT 가 살아 있었다 — 그게 바로
      연속 RT 의 동작이다. 연속 RT 를 끈 사람이 얕은 자리에서 재입력을 맞았다.

      RT 가 사는 구간의 위 경계는 **입력지점**이다. 위로 올라오면 RT 는 죽고,
      입력지점을 다시 넘어야 살아난다.
    """
    try:
        rt_setup(100, 50, 10, 20)          # 입력지점 1.00mm, 연속 RT 는 끈 상태
        if not step(200)[0]:
            return "깊게 눌렀는데 안 잡힌다"
        if step(30)[0]:
            return "0.30mm 까지 올렸는데 안 떼졌다"

        p, d = step(70)                    # 입력지점 위에서 0.40mm 되누른다
        if p:
            return f"입력지점 위(깊이 {d})에서 RT 가 걸렸다 — 비연속인데 연속처럼 산다"

        p, d = step(150)                   # 입력지점을 다시 넘으면 살아야 한다
        if not p:
            return f"입력지점을 넘었는데 안 눌린다 (깊이 {d})"
        return None
    finally:
        rt_restore()


@test("rt", "쉬는 상태에서 입력지점을 건너뛰지 않는다")
def t_rt_no_bypass():
    """
    ★ 위 수정의 위험한 쪽이다.

      `rt_arm` 을 아예 안 풀면 쉬는 상태에서 살짝만 눌러도 RT 가 걸려 절대
      입력지점을 건너뛴다. 원위치로 돌아오면 반드시 풀려야 한다.
    """
    try:
        rt_setup(100, 50, 10, 20)
        step(200); step(0)                 # 한 번 눌렀다 완전히 뗀다
        for um in (20, 40, 60, 80):        # 입력지점(1.00mm) 아래로만 누른다
            p, d = step(um)
            if p:
                return f"{um/100:.2f}mm(깊이 {d})에서 눌렸다 — 입력지점을 건너뛴다"
        return None
    finally:
        rt_restore()


@test("rt", "웹앱 경로로 RT 를 켜도 키가 안 떨어진다 (B3)")
def t_rt_reseed():
    """
    ★ 같은 조작이 CLI 로는 멀쩡하고 웹앱으로는 키를 떨어뜨렸다.

      peak 은 설정과 짝을 이루는 값이라 설정이 바뀌면 다시 잡아야 한다.
      전역 setter(keysSetRtFlags)는 그렇게 했는데 키별 명령(0xC5)만 빠져 있었다.

      RT 를 끈 채로 깊게 눌렀다 입력지점 바로 위까지 올리면 peak 이 깊은 자리에
      남는다. 그 상태에서 RT 를 켜면 `peak - d` 가 이미 해제 문턱을 넘어 있어
      **손을 전혀 안 움직였는데 그 자리에서 떼진다.**
    """
    idx = CELL_ST * COLS + CELL_CH
    orig = keycfg(idx)
    try:
        say("keys rt off")
        if not step(200)[0]:
            return "깊게 눌렀는데 안 잡힌다"
        if not step(105)[0]:
            return "입력지점 위인데 떼졌다"

        v = list(orig)
        v[12] = orig[12] | 0x01          # RT ON — 웹앱이 쓰는 길
        keycfg(idx, v)
        time.sleep(0.6)

        p, d = press_state()
        if not p:
            return f"RT 를 켠 순간 떨어졌다 (깊이 {d}) — 묵은 peak 이 남았다"
        return None
    finally:
        keycfg(idx, orig)
        say("keys inject off", "keys rt off")


# ── 3-e. 연타 ────────────────────────────────────────────────────────────

CH_GHOST, CH_SOCD_A = 12, 10
#
# 시험용 키코드.
#
# ★ **F13~F15 를 쓰면 안 된다.** macOS 에서 F14 는 화면 밝기 낮추기, F15 는 올리기다.
#   연타 시험이 그것을 수십 번 쏘아 **화면이 캄캄해졌다.** "기능 키니까 무해하겠지"
#   라고 짐작한 것이 틀렸다 — 무해한지는 호스트 OS 가 정한다.
#
# F23/F24 는 맥에 기본 배정이 없고 물리 키를 가진 키보드도 드물다.
#
KC_TEST_A, KC_TEST_B = 0x0072, 0x0073   # F23 / F24


def usb_counts():
    """(KBD IF0, EXK IF1) 전송 수. 프로토콜에 따라 어느 쪽으로 나가는지 본다."""
    o = say("usb stat")
    k = re.search(r"KBD\s+ready \d+\s+sent (\d+)", o)
    e = re.search(r"EXK\s+ready \d+\s+sent (\d+)", o)
    return (int(k.group(1)) if k else 0, int(e.group(1)) if e else 0)


def nkro_sent():
    m = re.search(r"EXK\s+ready \d+\s+sent (\d+)", say("usb stat"))
    return int(m.group(1)) if m else 0


def ghost_stat():
    """친 박자 수와 나간 NKRO 리포트 수. 둘을 견줘야 사라진 박자가 보인다."""
    m = re.search(r"연타\s+: 박자 (\d+),\s+NKRO 전송 (\d+)", say("qmk info"))
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def beats(sec):
    """그 시간 동안 나간 NKRO 리포트 수. 연타가 도는지 보는 자다."""
    a = nkro_sent()
    time.sleep(sec)
    return nkro_sent() - a


@test("ghost", "두 키를 쥐면 연타가 돌고, 한 키에서는 안 돈다 (B5)")
def t_ghost_count():
    """
    ★ 카운트를 **사건이 아니라 리포트에서** 센다.

      예전에는 누름 +1 / 놓음 -1 이었는데 그 앞에 게이트가 셋 있었다(enable,
      socdIsUsed, IS_BASIC_KEYCODE). 누름과 놓음 사이에 하나라도 바뀌면 짝이
      영영 깨진다.

      두 키로 연타를 돌리는 중에 하나를 SOCD 묶음에 넣고 둘 다 떼면, key_cnt 가
      1 남아 running 이 안 꺼진다. 그 뒤로 **키 하나만 눌러도 연타가 걸렸다.**

    ★ 시험 키를 F23/F24 로 바꿔 둔다. 연타는 리포트를 실제로 호스트에 쏘므로,
      평소 키코드 그대로 두면 화면에 글자가 쏟아진다.
    """
    h = hid()
    k0 = keycode(h, 0, CELL_ST, CELL_CH)
    k1 = keycode(h, 0, CELL_ST, CELL_CH + 1)
    try:
        keycode(h, 0, CELL_ST, CELL_CH, KC_TEST_A)
        keycode(h, 0, CELL_ST, CELL_CH + 1, KC_TEST_B)
        via_set(h, CH_GHOST, 1, 1)                 # 연타 켬
        say("keys inject live on")

        say("keys inject %d %d d 150" % (CELL_ST, CELL_CH),
            "keys inject %d %d d 150" % (CELL_ST, CELL_CH + 1))
        time.sleep(0.5)
        if beats(1.5) < 10:
            return "두 키를 쥐었는데 연타가 안 돈다"

        # 누른 채로 SOCD 묶음에 넣는다 — 게이트를 바꿔 짝을 깬다
        via_set(h, CH_SOCD_A, 2, KC_TEST_A >> 8, KC_TEST_A & 0xFF)
        via_set(h, CH_SOCD_A, 3, KC_TEST_B >> 8, KC_TEST_B & 0xFF)
        via_set(h, CH_SOCD_A, 1, 1)

        say("keys inject %d %d d 0" % (CELL_ST, CELL_CH)); time.sleep(0.5)
        say("keys inject %d %d d 0" % (CELL_ST, CELL_CH + 1)); time.sleep(0.8)

        via_set(h, CH_SOCD_A, 1, 0)
        say("keys inject %d %d d 150" % (CELL_ST, CELL_CH + 1))
        time.sleep(0.8)
        n = beats(2.0)
        if n > 10:
            return f"한 키만 눌렀는데 연타가 돈다 ({n} 개/2초)"
        return None
    finally:
        via_set(h, CH_GHOST, 1, 0)
        via_set(h, CH_SOCD_A, 1, 0)
        via_set(h, CH_SOCD_A, 2, 0, 0)
        via_set(h, CH_SOCD_A, 3, 0, 0)
        say("keys inject off", "keys inject live off")
        keycode(h, 0, CELL_ST, CELL_CH, k0)
        keycode(h, 0, CELL_ST, CELL_CH + 1, k1)
        h.close()


@test("ghost", "박자가 하나도 안 사라진다 (B6)")
def t_ghost_no_merge():
    """
    한 박자는 리포트 두 개다 — 빈 것, 원래대로. 아래 계층이 큐가 아니라 **최신 상태
    한 칸**이라, 앞 전송이 나가 있을 때 뒤엣것이 덮으면 그 박자가 통째로 사라진다.

    ★ 조사에서는 위험해 보였는데 **재서 보니 안 일어난다.**

      슬롯 내용을 무장 시점에 tx_report 로 복사하므로 뒤에 슬롯을 덮어써도 나가는
      전송이 안 상한다. 박자를 잃으려면 한 전송(약 125us) 안에 상태가 **세 번**
      바뀌어야 하는데, 설정 가능한 가장 빠른 박자가 10ms 라 80배 여유다.

      그래도 시험으로 못 박아 둔다 — 전송 경로를 손대다 그 복사를 없애면 바로 샌다.

    가장 빠른 설정(반복 10ms)에서 본다. 느린 쪽은 더 여유로우므로 볼 것이 없다.
    """
    h = hid()
    k0 = keycode(h, 0, CELL_ST, CELL_CH)
    k1 = keycode(h, 0, CELL_ST, CELL_CH + 1)
    try:
        keycode(h, 0, CELL_ST, CELL_CH, KC_TEST_A)
        keycode(h, 0, CELL_ST, CELL_CH + 1, KC_TEST_B)
        via_set(h, CH_GHOST, 3, 1)                 # 반복 = 10ms (최소)
        via_set(h, CH_GHOST, 1, 1)
        say("keys inject live on")
        say("keys inject %d %d d 150" % (CELL_ST, CELL_CH),
            "keys inject %d %d d 150" % (CELL_ST, CELL_CH + 1))
        time.sleep(1.0)

        b0, n0 = ghost_stat()
        time.sleep(5.0)
        b1, n1 = ghost_stat()
        db, dn = b1 - b0, n1 - n0

        if db < 50:
            return f"박자가 거의 안 돈다 ({db} 개) — 시험 조건이 안 됐다"
        if dn != db * 2:
            return f"박자 {db} 개인데 리포트가 {dn} 개다 — {(db * 2 - dn) / 2:.1f} 박자가 사라졌다"
        return None
    finally:
        via_set(h, CH_GHOST, 1, 0)
        via_set(h, CH_GHOST, 3, 8)                 # 기본값으로
        say("keys inject off", "keys inject live off")
        keycode(h, 0, CELL_ST, CELL_CH, k0)
        keycode(h, 0, CELL_ST, CELL_CH + 1, k1)
        h.close()


def layout_cell(kc):
    """펌웨어 키맵(keyboards/<보드>/layout.h)에서 그 키코드가 있는 셀.

    ★ **VIA 키맵이 아니다.** 보정 취소 조합을 보는 keysComboHeld() 는 보드의
      layout.h 표를 읽으므로, 사용자가 VIA 로 리맵해도 조합은 그 자리 그대로다.
      시험이 VIA 쪽에서 찾으면 엉뚱한 셀을 집는다 — Esc 는 VIA 에서 GESC 라
      아예 못 찾았다 (2026-09-18).
    """
    board = "wish61-he" if dev.PID == 0x5305 else "wish60-he-7u"
    src   = open("%s/../keyboards/%s/layout.h"
                 % (__file__.rsplit("/", 1)[0], board)).read()
    body  = re.search(r"keys_keymap\[[^\]]*\]\[[^\]]*\]\s*=\s*\{(.*?)\n\};",
                      src, re.S)
    if not body:
        return None
    for st, row in enumerate(re.findall(r"\{([^{}]*)\}", body.group(1))):
        for ch, v in enumerate(re.findall(r"0x([0-9A-Fa-f]{2})", row)):
            if int(v, 16) == kc:
                return st, ch
    return None


def cal(h, sub=0):
    """보정 명령과 상태. 돌아오는 것은 (진행 중, 끝난 키, 전체 키)."""
    r, _ = dev._cmd(h, [0xC7, sub])
    return r[2], r[3], r[4]


CAL_START, CAL_CANCEL = 1, 3


@test("host", "보정 중에는 키가 호스트로 안 나간다 (#1)")
def t_cal_report_gate():
    """
    ★ 막는 일이 보정이 아니라 **콘솔 명령**에 붙어 있었다.

      `keys cal` 은 report_off 로 덮인 길이라 조용했는데, 웹 도구가 부르는 HID
      경로에는 그게 없었다. 보정은 63키를 다 눌러야 끝나는 일이라 그게 그대로
      호스트로 가면 Backspace 가 페이지를 뒤로 보내고 Super 가 시작 메뉴를 연다
      — 보정 화면이 사라진다 (이슈 #1).

    ★ 콘솔이 아니라 **HID 로** 시작해야 잡힌다. CLI 로 걸면 옛 펌웨어에서도
      조용해서 시험이 늘 초록이다.
    """
    h = hid()
    try:
        say("keys inject live on")
        say("keys inject %d %d d 300" % (CELL_ST, CELL_CH))
        time.sleep(0.4)
        if not held():
            return "주입한 키가 호스트에 안 보인다 — 시험의 전제가 깨졌다"

        cal(h, CAL_START)
        time.sleep(0.4)
        k = held()
        if k:
            return f"보정 중인데 키가 호스트로 갔다 — {['0x%02X' % x for x in k]}"

        cal(h, CAL_CANCEL)
        time.sleep(0.4)
        if not held():
            return "보정을 취소했는데 리포트가 안 살아났다"
        return None
    finally:
        cal(h, CAL_CANCEL)
        say("keys inject off", "keys inject live off")
        h.close()


@test("host", "웹 도구가 조용해지면 보정이 스스로 풀린다 (#1)")
def t_cal_idle_release():
    """
    ★ 문지기가 보정을 보기 시작하면 **끝나지 않은 보정 = 죽은 키보드**다.

      보정 중에 웹 도구 탭을 닫으면 장치는 "끝내라" 는 말을 못 듣는다. 나가는
      길이 없으면 사용자는 USB 를 뽑기 전까지 키보드가 고장 난 줄 안다.
      문지기 한 줄과 **반드시 같이** 있어야 하는 장치다.

      도구는 진행률을 그리려고 계속 상태를 묻는다. 그 물음이 끊기면 스스로 접는다.
    """
    h = hid()
    try:
        cal(h, CAL_START)
        time.sleep(0.5)
        if cal(h)[0] != 1:
            return "보정이 시작되지 않았다 — 시험의 전제가 깨졌다"

        time.sleep(6.5)                   # KEYS_CAL_IDLE_MS 5초 + 여유
        if cal(h)[0] != 0:
            return "6.5초를 기다렸는데 보정이 안 풀렸다 — 탭이 닫히면 키보드가 죽는다"
        return None
    finally:
        cal(h, CAL_CANCEL)
        h.close()


@test("host", "보정 중에 Ctrl+Esc 로 빠져나온다 (#1)")
def t_cal_combo_escape():
    """
    ★ 콘솔이 없는 사용자도 나올 수 있어야 한다.

      콘솔에는 Ctrl+Esc 취소가 있었지만(keysCliKeep) HID 경로에는 없었다.
      같은 조합을 쓴다 — 보정 중에 Ctrl 과 Esc 를 동시에 누를 일은 없다.

    ★ 호스트가 조용해지기를 기다리는 길과 **둘 다** 있어야 한다. 무응답 해제는
      5초가 걸리고, 그 사이에도 사람은 키보드를 되찾을 수 있어야 한다.
    """
    h = hid()
    try:
        c1 = layout_cell(0xE0)            # Left Ctrl
        c2 = layout_cell(0x29)            # Esc
        if c1 is None or c2 is None:
            return "키맵에서 Ctrl 또는 Esc 를 못 찾았다"

        cal(h, CAL_START)
        time.sleep(0.3)
        if cal(h)[0] != 1:
            return "보정이 시작되지 않았다 — 시험의 전제가 깨졌다"

        say("keys inject %d %d d 300" % c1, "keys inject %d %d d 300" % c2)
        time.sleep(0.8)
        if cal(h)[0] != 0:
            return "Ctrl+Esc 를 눌렀는데 보정이 안 풀렸다"
        return None
    finally:
        cal(h, CAL_CANCEL)
        say("keys inject off")
        h.close()


@test("host", "부트 프로토콜에서 키가 나간다 (B1)")
def t_boot_protocol():
    """
    ★ BIOS·부트로더는 **부트 프로토콜**만 안다.

      호스트가 SET_PROTOCOL 로 그것을 요구하는데, 그 요청을 스택의 weak 스텁이
      삼키고 keyboard_protocol_get() 은 언제나 1 을 돌려주고 있었다. QMK 는
      `keyboard_protocol && nkro` 일 때 6KRO 를 아예 안 보내므로, 우리 기본인
      NKRO 에서는 **IF0 으로 아무것도 안 나갔다** — 실측으로 KBD sent 1,
      EXK nkro sent 6440 이었다.

      부트 프로토콜을 요구하는 것은 BIOS 뿐이라 책상에서는 재현할 방법이 없다.
      `qmk proto` 로 같은 자리에 값을 넣어 흉내 낸다.
    """
    h = hid()
    k0 = keycode(h, 0, CELL_ST, CELL_CH)
    try:
        keycode(h, 0, CELL_ST, CELL_CH, KC_TEST_A)
        say("keys inject live on")

        for proto, kbd_want, exk_want in ((1, 0, 2), (0, 2, 0)):
            say("qmk proto %d" % proto)
            a = usb_counts()
            say("keys inject %d %d d 150" % (CELL_ST, CELL_CH)); time.sleep(0.4)
            say("keys inject %d %d d 0" % (CELL_ST, CELL_CH)); time.sleep(0.4)
            b = usb_counts()
            dk, de = b[0] - a[0], b[1] - a[1]

            if proto == 0 and dk == 0:
                return "부트 프로토콜인데 IF0 으로 아무것도 안 나간다 — BIOS 에서 안 먹는다"
            if proto == 1 and de == 0:
                return "리포트 프로토콜인데 IF1 로 아무것도 안 나간다"
        return None
    finally:
        say("qmk proto 1")
        say("keys inject off", "keys inject live off")
        keycode(h, 0, CELL_ST, CELL_CH, k0)
        h.close()


@test("fail", "스캔이 죽으면 전 키를 놓는다 (A4)")
def t_scan_dead_release():
    """
    ★ 안전한 쪽으로 실패해야 한다.

      DMA 완료 대기가 실패하면 그 스텝부터 끝까지 판정이 안 돌아 `pressed[]` 가
      직전 값으로 얼어붙는다. 눌려 있던 키가 **눌린 채로 굳고 손을 떼도 호스트는
      모른다.** ADC 가 안 돌아오면 영원히 그 상태다.

      "키보드가 안 먹는다" 는 뽑았다 꽂으면 된다. **"키 하나가 계속 눌려 있다" 는
      그 사이에 글자를 쏟아붓는다.** 같은 고장인데 피해가 다르다.
    """
    h = hid()
    k0 = keycode(h, 0, CELL_ST, CELL_CH)
    try:
        keycode(h, 0, CELL_ST, CELL_CH, KC_TEST_A)
        say("keys inject live on")
        say("keys inject %d %d d 150" % (CELL_ST, CELL_CH))
        time.sleep(0.6)
        if not held():
            return "누름이 호스트에 안 갔다"

        say("keys inject fail on")          # ADC 가 죽은 상황
        time.sleep(0.8)
        k = held()
        if k:
            return f"스캔이 죽었는데 키가 눌린 채로 남았다 — {['0x%02X' % x for x in k]}"

        say("keys inject fail off")         # 복구되면 다시 잡혀야 한다
        time.sleep(0.8)
        if not held():
            return "ADC 가 돌아왔는데 다시 안 잡힌다"
        return None
    finally:
        say("keys inject fail off")
        say("keys inject off", "keys inject live off")
        keycode(h, 0, CELL_ST, CELL_CH, k0)

        # ★ 이 시험은 타임아웃을 **일부러** 수백만 번 만든다. 안 지우면 다음 실행의
        #   `link` 항목이 그것을 보고 "ADC 가 죽었다" 로 잘못 잡는다. 실제로 그랬다.
        #   시험이 만든 흔적은 시험이 지운다 — 설정·기준값과 같은 규율이다.
        stat_clear(h)
        h.close()


@test("fail", "보정이 안 된 채로 남지 않는다 (B2)")
def t_cal_alive():
    """
    ★ 부팅 보정 실패 경로는 **리셋을 거쳐야** 재현된다.

      keysCalibrate 는 1152 스캔 중 한 번의 타임아웃에도 포기하고, is_calibrated 가
      false 면 판정이 아예 안 돌아 모든 키가 무반응이다. 복구 수단이 `keys cal` 을
      손으로 치는 것뿐이었다.

      강제 실패 플래그를 .noinit 에 둬서 리셋을 넘어 살아남게 했고, 그 절차는
      17편에 적어 뒀다 — 여기서는 **지금 보정돼 있는지**만 본다. 리셋은 USB 를
      끊어 시험 흐름을 깨므로 자동 시험에 넣지 않는다.
    """
    o = say("keys info")
    if "calibrated  : 1" not in o:
        return "보정이 안 된 상태다 — 이 상태에서는 모든 키가 무반응이다"
    return None


# ── 3-f. 설정 채널 ───────────────────────────────────────────────────────

# 플래시를 안 쓰는 왕복만으로 루프가 이보다 오래 멎으면 어딘가 기다리는 것이다.
# 실측 0.5ms. 예전 코드는 응답을 못 실으면 그 자리에서 100ms 를 돌았다 (B11).
LOOP_STALL_US = 5000


def loop_stat():
    """메인 루프 한 바퀴의 최대 시간과 초과 횟수."""
    m = re.search(r"루프 한 바퀴  : max (\d+) us,\s+\d+us 초과 (\d+) 회", say("qmk info"))
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def hammer(h, rounds=4, switch=True):
    """
    설정 채널을 몰아친다.

    ★ switch 를 켜면 프로파일 전환을 섞는다. 전환은 플래시를 쓰고 그동안 인터럽트가
      꺼지므로, 그 사이에 전송 완료를 놓치면 응답 하나가 붕 뜬다 — 이 통로에서
      응답이 사라지거나 늦게 나가면 호스트가 그것을 **다음 명령의 응답으로
      읽는다** (16편). 응답 소실을 보는 시험은 이걸 켜야 뜻이 있다.

    ★ 루프 정지를 보는 시험은 반드시 끈다. 플래시 쓰기는 **정상적으로** 루프를
      36ms 멎게 한다(실측). 그걸 섞으면 무엇이 멎게 했는지 못 가린다.

    돌려주는 것 : (왕복 수, 응답 없음, 명령 바이트 어긋남)
    """
    n = lost = bad = 0

    for p in range(rounds):
        if switch:
            r, _ = dev._cmd(h, [0xC8, 1, p % 4])       # 전환 = 플래시 쓰기
            n += 1
            if not r:
                lost += 1
            time.sleep(0.05)

        for i in range(48):                            # 키 설정
            r, _ = dev._cmd(h, [0xC5, 0x00, i])
            n += 1
            if not r:
                lost += 1
            elif r[0] != 0xC5:
                bad += 1

        for off in range(0, 512, 28):                  # 키맵
            r, _ = dev._cmd(h, [0x12, (off >> 8) & 0xFF, off & 0xFF, 28])
            n += 1
            if not r:
                lost += 1
            elif r[0] != 0x12:
                bad += 1

    return n, lost, bad


@test("usb", "설정 왕복이 하나도 안 사라지고 안 어긋난다 (B9)")
def t_via_roundtrip():
    """
    ★ 응답이 **어긋나는 것**까지 본다. 사라지는 것만 세면 반만 보는 것이다.

      이 통로에는 순번이 없어 요청 하나에 응답 하나로만 짝을 맞춘다. 한 번 밀리면
      그 뒤 모든 응답이 한 칸씩 밀리고 재시도로도 못 푼다. 되비친 명령 바이트가
      유일한 태그라 그것을 대조한다.
    """
    h = hid()
    p0 = profile(h)

    try:
        n, lost, bad = hammer(h)

        if lost:
            return f"{n} 왕복 중 {lost} 건이 응답이 없다"
        if bad:
            return f"{n} 왕복 중 {bad} 건이 다른 명령의 응답이다 — 줄이 밀렸다"
        return None
    finally:
        profile(h, p0)
        time.sleep(0.5)
        h.close()


@test("usb", "왕복이 몰려도 메인 루프가 안 멎는다 (B11)")
def t_loop_not_stalled():
    """
    ★ 태스크 시간으로는 안 보인다.

      keyboard_task 자체는 짧은데 **다음 호출이 안 오는** 종류의 정지가 있다.
      설정 응답을 못 실으면 그 자리에서 최대 100ms 를 돌던 코드가 그랬다 —
      그동안 스캔도 리포트도 멎지만 task_us 에는 한 글자도 안 남는다.

      그래서 루프 간격을 따로 잰다. 플래시 쓰기(6ms)는 정상이므로 그보다 넉넉히
      위를 기준으로 삼는다.
    """
    h = hid()
    p0 = profile(h)

    try:
        say("qmk reset")                 # 창을 잡는다 — 굽기·부팅 잡음을 뺀다
        hammer(h, switch=False)          # 플래시 쓰기를 섞지 않는다 (위 설명)
        mx, over = loop_stat()

        if mx is None:
            return "qmk info 에서 루프 간격을 못 읽었다"
        if mx > LOOP_STALL_US:
            return (f"루프가 {mx}us 멎었다 — 왕복만으로는 {LOOP_STALL_US}us 를 "
                    f"넘으면 안 된다 (실측 0.5ms)")
        if over:
            return f"루프가 {over} 번 크게 멎었다 (최대 {mx}us)"
        return None
    finally:
        profile(h, p0)
        time.sleep(0.5)
        h.close()


def defer_cnt():
    """ISR 에서 온 일을 메인 루프로 미룬 횟수."""
    m = re.search(r"ISR 미루기\s+: (\d+) 회", say("keys info"))
    return int(m.group(1)) if m else None


@test("usb", "설정 명령이 ISR 에서 표를 안 만든다 (B7)")
def t_cfg_race():
    """
    설정 채널의 우리 확장은 USB **인터럽트**에서 처리되는데, 그 명령들이 판정용
    표를 다시 만든다. 표를 읽는 판정은 메인 루프다. 그래서 미룬다 — 만드는 쪽과
    읽는 쪽이 같은 문맥이 되면 경합이 아예 없어진다 (keys.c 의 "미룬다" 절).

    ★ **이 시험은 재현이 아니라 보증이다.** 솔직히 적어 둔다.

      유령 입력을 실제로 만들어 보려 했지만 **고치기 전 펌웨어에서도 안 났다.**
      인터럽트는 메인 루프를 끊지만 그 반대는 안 되므로, ISR 안의 리빌드는 판정에
      대해 원자적이다 — 중간 상태를 밖에서 볼 수가 없다. 키를 눌러 둔 채 같은 값을
      300번씩 세 차례 쏘고 리포트를 셌는데 전후 모두 0 장이었다.

      그래서 확률(유령이 안 났다)이 아니라 **사실(ISR 이 표를 안 만든다)** 을 본다.
      미루기 카운터가 늘면 그 길이 실제로 걸린 것이고, 늘지 않으면 어디선가 ISR 이
      표를 직접 만들고 있다는 뜻이다.

    ★ 리포트 수는 그대로 본다. 늘면 그건 그것대로 파고들 자리다.
    """
    idx  = CELL_ST * 8 + CELL_CH
    vals = keycfg(idx)                      # 지금 값 — 그대로 되쏜다
    h    = hid()                            # ★ keycfg 가 제 핸들을 열므로 그 뒤에 연다

    try:
        say("keys inject live on")
        say("keys inject %d %d d 150" % (CELL_ST, CELL_CH))
        time.sleep(0.8)

        if not press_state()[0]:
            return "주입한 키가 안 눌렸다 — 시험이 안 된다"

        d0     = defer_cnt()
        before = nkro_sent()

        for _ in range(200):
            dev._cmd(h, [0xC5, 0x01, idx] + list(vals))

        time.sleep(0.8)
        after = nkro_sent()
        d1    = defer_cnt()

        if d0 is None or d1 is None:
            return "keys info 에서 미루기 수를 못 읽었다"
        if d1 <= d0:
            return (f"미루기가 한 번도 안 걸렸다 ({d0} -> {d1}) — "
                    f"ISR 이 표를 직접 만들고 있다")
        if after != before:
            return (f"같은 값을 되쏘는 동안 리포트가 {after - before} 장 나갔다 "
                    f"— 설정이 안 바뀌었는데 판정이 흔들렸다")
        return None
    finally:
        say("keys inject off", "keys inject live off")
        h.close()


# ── 4. 기준값 래치 ───────────────────────────────────────────────────────

@test("latch", "상향 글리치가 기준값을 영구히 끌어올린다 (A2)", xfail=True)
def t_latch_stuck():
    """
    ★ 아직 안 고쳤다. **재현되는 것이 지금은 통과**다.

      +100/표본 글리치 뒤 정상값으로 되돌려도 깊이가 안 줄어든다. d 가 밴드 밖이라
      하향 보정이 아예 안 돌기 때문이다. 회복은 재보정뿐이다.
    """
    try:
        say("keys inject %d %d d 0" % (CELL_ST, CELL_CH))
        base_raw = int(re.search(r"raw\s+(\d+)", say("keys inject")).group(1))

        say("keys inject %d %d %d" % (CELL_ST, CELL_CH, base_raw + 100))
        time.sleep(2)
        say("keys inject %d %d %d" % (CELL_ST, CELL_CH, base_raw))

        d0, _ = depth()
        time.sleep(6)
        d1, _ = depth()

        if d0 is None or d0 < DRIFT_BAND:
            return f"글리치가 밴드를 못 넘겼다 (깊이 {d0}) — 시험 조건이 안 됐다"
        if abs(d1 - d0) > DRIFT_STEP:
            return f"기준값이 회복됐다 ({d0} -> {d1}) — 고쳐졌나?"
        return None
    finally:
        # ★ 이 시험은 **일부러 기준값을 갇히게 만든다.** 되돌리지 않으면 그 키가
        #   실물에서도 눌린 것으로 남는다 — 실제로 X 키가 0.9mm 눌린 채로 남았다.
        #   회복 수단이 재보정뿐인 것이 이 버그의 성질이므로 여기서 재보정한다.
        say("keys inject off")
        say("keys base", wait=3.0)


# ── 4-b. 뒷정리 확인 ─────────────────────────────────────────────────────

@test("clean", "시험이 끝난 뒤 눌린 키가 없다")
def t_no_stuck():
    """
    ★ 시험 자체가 스턱 키를 만들 수 있다.

      주입 중에는 리포트가 막히지만 끄는 순간 풀린다. 그때 문턱이 이상한 상태로
      남아 있으면 그 키가 눌린 채 호스트로 나간다 — 터미널에 글자가 쏟아진다.
      실제로 한 번 냈다. 마지막에 반드시 확인한다.
    """
    say("keys inject off")
    a = re.search(r"EXK\s+ready \d+\s+sent (\d+)", say("usb stat"))
    time.sleep(2.5)
    b = re.search(r"EXK\s+ready \d+\s+sent (\d+)", say("usb stat"))
    if a and b and int(b.group(1)) != int(a.group(1)):
        return "아무도 안 치는데 리포트가 나간다 — 키가 눌린 채로 남았다"
    return None


@test("clean", "기준값이 실제 값에 붙어 있다")
def t_base_sane():
    """
    ★ "리포트가 안 나간다" 로는 못 잡는다.

      기준값이 295 카운트 갇혀 있어도 입력지점(334)을 안 넘으면 리포트는 조용하다.
      그런데 화면에는 **0.9mm 눌린 것으로** 보인다. 실제로 그렇게 남긴 적이 있다.

      기준값(keys key)과 실제 값(keys dump)을 직접 견준다. 아무도 안 누르고 있으면
      둘이 잡음 폭 안에서 붙어 있어야 한다.
    """
    m = re.search(r"기준값 (\d+)", say("keys key %d %d" % (CELL_ST, CELL_CH)))
    if not m:
        return "기준값을 못 읽었다"
    base = int(m.group(1))

    o = say("keys dump", wait=3.0)
    row = re.search(r"^\s+s%d\s+(.+)$" % CELL_ST, o, re.M)
    if not row:
        return "keys dump 를 못 읽었다"
    raw = int(row.group(1).split()[CELL_CH])

    d = base - raw
    # 실측 잡음 p-p 가 누적 눈금 44 다. 그 두 배까지는 정상으로 본다
    if abs(d) > 90:
        return f"기준값이 {d} 카운트 떠 있다 (기준 {base}, 실제 {raw}) — 갇혔다"
    return None


# ── 5. 성능 ──────────────────────────────────────────────────────────────

@test("perf", "스캔이 예산 안이다")
def t_perf():
    m = re.search(r"keysUpdate : (\d+) us", say("keys time", wait=2.0))
    us = int(m.group(1))
    # 8kHz 예산 125us. 실측 26us 라 두 배까지는 여유로 본다
    return None if us <= 50 else f"keysUpdate {us}us — 예산 대비 너무 크다"


@test("perf", "태스크 평균이 예산 안이다")
def t_task():
    """
    ★ 125us 초과 **횟수**로는 판정하지 않는다.

      플래시 쓰기(설정 저장·프로파일 전환·굽기)는 XIP 라 인터럽트를 막아야 하고,
      그동안 태스크가 통째로 멎는다. 시험 자체가 설정을 쓰므로 이 시험이 그 초과를
      만들어 낸다 — 그걸로 판정하면 늘 빨간불이다.

      평균과 최대를 본다. 평균이 늘면 진짜 회귀다.
    """
    o = say("qmk info")
    m = re.search(r"keyboard_task : last \d+ us, avg (\d+) us, max (\d+) us", o)
    if not m:
        return "qmk info 를 못 읽었다"
    avg, mx = int(m.group(1)), int(m.group(2))
    if avg > 10:
        return f"태스크 평균 {avg}us — 실측 2us 대비 너무 크다"
    if mx > 2000:
        return f"태스크 최대 {mx}us — 플래시 쓰기(약 1.7ms)보다 크다"
    return None


# ── 표로 찍기 ────────────────────────────────────────────────────────────

def w(t):
    """
    화면에서 차지하는 칸 수. 한글은 두 칸이다.

    ★ len() 으로 맞추면 표가 어긋난다. 한글 항목 이름을 쓰는 한 피할 수 없다.
    """
    n = 0
    for ch in t:
        o = ord(ch)
        n += 2 if (0x1100 <= o <= 0x115F or 0x2E80 <= o <= 0xA4CF
                   or 0xAC00 <= o <= 0xD7A3 or 0xF900 <= o <= 0xFAFF
                   or 0xFE30 <= o <= 0xFE6F or 0xFF00 <= o <= 0xFF60
                   or 0xFFE0 <= o <= 0xFFE6) else 1
    return n


def pad(t, n):
    return t + " " * max(0, n - w(t))


COL_G, COL_N, COL_R = 8, 46, 14

MARK = {
    "ok":    "OK",
    "bad":   "[E_]",
    "xfail": "알려진 문제",
    "xpass": "[E_] 안 남",
}


def row(g, name, mark, secs):
    print(f"  {pad(g, COL_G)}{pad(name, COL_N)}{pad(MARK[mark], COL_R)}{secs:5.1f}s")


def rule():
    print("  " + "─" * (COL_G + COL_N + COL_R + 6))


# ── 돌리기 ───────────────────────────────────────────────────────────────

def main():
    global VERBOSE

    # ★ 줄마다 바로 흘린다. 파이프로 받으면 파이썬이 통째로 버퍼링해서, 6분 동안
    #   아무것도 안 나오다가 끝에 한꺼번에 쏟아진다 — 도는 중인지 멈춘 건지 모른다.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass

    args = [a for a in sys.argv[1:] if a != "-v"]
    VERBOSE = "-v" in sys.argv[1:]
    groups = set(args)

    """
    ★★ 시험 중에는 **키보드를 만지면 안 된다.**

      `keys inject` 로 값을 갈아 끼워 보는데, 그 사이 실제로 키를 누르면 판정이
      섞인다. 특히 `clean`(끝난 뒤 눌린 키가 없다)은 문자 그대로 "아무도 안 치는데
      리포트가 나가나" 를 보므로 **치면 반드시 실패한다.**

      2026-08-29 에 이걸로 두 번 헛짚었다 — 한 번은 rt B4, 한 번은 clean 이 깨져서
      이식이 뭔가 깼다고 의심했는데, 그 사이에 그 키보드로 타이핑하고 있었다.
      실패 항목이 실행마다 다르면 오염을 먼저 의심할 것.
    """
    dev.lock("he_test.py")      # 다른 도구가 같은 보드에 붙는 것을 막는다
    print("★ 시험이 끝날 때까지 이 키보드를 만지지 말 것 (누르면 판정이 섞인다)")
    print("시험 전 설정을 적어 둔다 — 끝나면 되돌린다")
    try:
        press0, release0 = cfg_um()
    except Exception as e:
        sys.exit(f"[E_] 장치에 못 붙었다 — {e}")
    print(f"  입력지점 {press0/100:.2f} mm,  해제지점 {release0/100:.2f} mm\n")

    print(f"  {pad('단계', COL_G)}{pad('항목', COL_N)}{pad('결과', COL_R)}   시간")
    rule()

    n_ok = n_bad = n_x = 0
    bad  = []
    t_all = time.time()

    try:
        for group, name, fn, xfail in TESTS:
            if groups and group not in groups:
                continue

            t0 = time.time()
            try:
                why = fn()
            except Exception as e:
                why = f"시험이 터졌다 — {e}"
            dt = time.time() - t0

            if xfail:
                if why is None:
                    mark, ok = "xfail", True
                    n_x += 1
                else:
                    mark, ok = "xpass", False
                    why = "알려진 문제가 재현이 안 된다 — " + why
                    n_bad += 1
            else:
                mark, ok = ("ok", True) if why is None else ("bad", False)
                n_ok += ok
                n_bad += (not ok)

            row(group, name, mark, dt)
            if not ok:
                bad.append((group, name, why))

        rule()
        print(f"  {pad('', COL_G)}"
              f"{pad(f'통과 {n_ok} · 실패 {n_bad} · 알려진 문제 {n_x}', COL_N + COL_R)}"
              f"{time.time() - t_all:5.1f}s")
    finally:
        # 순서 — 설정 먼저, 주입 나중 (그 사이 리포트가 살아나면 안 된다)
        say("keys cfg press %d" % press0,
            "keys cfg release %d" % release0)
        say("keys inject off")
        say("keys base", wait=3.0)      # 갇힌 기준값이 남지 않게

    if bad:
        print("\n파고들 것")
        for g, name, why in bad:
            print(f"  · [{g}] {name}\n      {why}")
    else:
        print("\n문제 없다" + (f"  (알려진 문제 {n_x} 건은 그대로 재현됨)" if n_x else ""))

    print("\n설정을 되돌리고 기준값을 다시 잡았다")
    return 1 if n_bad else 0


if __name__ == "__main__":
    sys.exit(main())
