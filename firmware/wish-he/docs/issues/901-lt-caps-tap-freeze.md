# 901 — LT(n, Caps) 를 짧게 탭하면 키보드가 멎는다

| | |
|---|---|
| 이슈 | 없음 (사용자 문의로 들어옴) |
| 신고 | 2026-11-28, 사용자 문의 |
| 신고된 환경 | 61키 HE 보드 (wish61-he), 배포 펌웨어 (최신은 `V261027R1`) |
| 분석한 소스 | `e9a886b` (`V261028R1`) |
| 상태 | 고침 (2026-11-28, wish61-he 에서 확인, 배포 전) |
| 자리 | `qmkUpdate()`, `src/ap/modules/qmk/qmk.c` |

## 증상

Caps Lock 자리에 `LT(3, KC_CAPS)` 를 넣었다. 길게 누르면 3번 레이어가 되는데,
**짧게 탭하면 키보드가 그냥 멎는다.**

## 무슨 일이 일어나는가

흐름은 **코드에서 읽은 것**이고, 결과는 **장치로 쟀다** — wish61-he `V260918R1` 에서
`LT(1, KC_CAPS)` 를 탭하자 CLI 도 USB 쓰기도 답하지 않았다. 다시 꽂아야 살아났다.

1. LT 키를 탭으로 떼면 QMK 가 Caps 를 누르고, **Caps 일 때만** 80ms 를 기다린 뒤 뗀다.
   다른 키는 `TAP_CODE_DELAY` 가 0 이라 안 기다린다.

   ```c
   /* src/ap/modules/qmk/quantum/action.c:705 */
   if (action.layer_tap.code == KC_CAPS_LOCK) {
       wait_ms(TAP_HOLD_CAPS_DELAY);          /* 80 */
   ```

2. 우리 `wait_ms()` 는 `delay()` 이고, `delay()` 는 기다리는 동안 메인 루프를 돌린다.
   그 안에 `qmkUpdate()` 가 있다.

   ```c
   /* src/ap/modules/qmk/port/platforms/wait.c:5 */   wait_ms(ms) -> delay(ms)
   /* src/bsp/bsp.c:35 */                             while (...) cliLoopIdle();
   /* src/ap/ap.c:60 */                               cliLoopIdle() -> moduleUpdate()
   /* src/ap/ap.c:53 */                               update() -> qmkUpdate() -> keyboard_task()
   ```

3. QMK 는 `action_exec()` 가 **끝난 뒤에** 그 줄을 처리됨으로 적는다.

   ```c
   /* src/ap/modules/qmk/quantum/keyboard.c:572 */
   action_exec(MAKE_KEYEVENT(row, col, key_pressed));
   ...
   matrix_previous[row] = current_row;        /* 이 줄이 바깥 처리 끝에 있다 */
   ```

   그래서 안쪽 `keyboard_task()` 가 **같은 뗌을 새 변화로 보고 또 처리하고**, 또 탭이라
   또 80ms 를 기다리고, 또 들어온다. 끝없이 겹쳐 스택이 넘친다. CLI 도 같은 루프라
   답하지 않는다.

## 왜 지금까지 안 드러났나

- 홀드는 `wait_ms` 를 안 부른다. 신고대로 "홀드는 되는데 탭만 멎는다"
- 기본 키맵에 LT·MT 로 Caps 를 탭하는 자리가 없다
- 시험(`he_test.py`)이 쓰는 키코드는 Z · X · F23 · F24 뿐이었다

같은 길을 타는 것이 더 있다 (코드에서 읽음): Caps 가 들어간 MT · `tap_code16(KC_CAPS)`
(80ms), 키 오버라이드의 컨슈머 키 대체(10ms), `SS_DELAY` 가 든 매크로. 모두 0 이
아닌 `wait_ms` 를 QMK 처리 안에서 부른다.

## 고칠 자리

`qmkUpdate()` 가 다시 들어오지 않게 막는다. 들어와 있으면 그냥 돌아간다.

```c
static bool in_task = false;

if (in_task) return;
in_task = true;
...
in_task = false;
```

기다리는 동안 스캔(`keysUpdate`)과 USB 는 그대로 돈다. 눌림은 매트릭스 비트맵에
남았다가(`port/matrix.c` 가 비트맵을 읽기만 한다) 기다림이 끝나면 처리된다. Caps
눌림 리포트는 인터럽트 쪽으로 이미 실려 있어(`hidKbdSetReportRaw` 가 `kbdArm`) 80ms
동안 루프가 QMK 를 건너뛰어도 호스트에 간다.

### 생각했다가 접은 길

| 대안 | 왜 안 되나 |
|---|---|
| `wait_ms()` 를 빈 루프로 | 기다리는 동안 스캔도 멎는다. 래피드 트리거 추적이 80ms 끊긴다. 막을 것은 QMK 하나다 |
| `TAP_HOLD_CAPS_DELAY 0` | Caps 하나만 피한다. 같은 길의 매크로 지연·키 오버라이드는 그대로 멎는다. 0 이면 macOS 가 짧은 Caps 를 무시할 수도 있다 (QMK 가 80 을 둔 이유) |
| `delay()` 에서 `cliLoopIdle()` 을 빼기 | CLI 명령들이 `delay` 로 기다리는 동안 스캔·리포트가 계속 돌기를 기대고 있다 (`qmk rate` 의 `delay(200)` 등) |

## 시험

`he_test.py` 의 `host` 무리 — "LT(n, Caps) 를 탭해도 키보드가 안 멎는다".

- s0/ch0 칸을 `LT(1, KC_CAPS)`(0x4139)로 바꾸고 `keys lat run 2 100` 으로 두 번 탭한다.
  QMK 까지 가야 재현되므로 live 주입이다. 호스트의 Caps Lock 이 켜졌다 꺼진다
- 탭 뒤 CLI 가 답하는지, 그리고 "루프 한 바퀴 20ms 초과" 가 **탭 수와 같은지** 본다.
  같아야 탭이 정말 80ms 를 기다린 것이다

★ **CLI 로 누름과 뗌을 따로 보내면 안 된다.** 처음에 그렇게 짰더니 왕복 시간 때문에
  누른 시간이 TAPPING_TERM(200ms)을 넘나들어 탭이 홀드로 갔다. 홀드는 안 기다리므로
  시험이 아무것도 안 하고 통과한다 — 3번 중 0번, 4번 중 3번 기다렸다. 펌웨어 안에서
  50~150ms 로 두드리는 `keys lat run` 으로 바꾸고 기다림 횟수를 같이 본다.

★ 멎은 장치 앞에서 시험 도구가 영원히 섰다. 시리얼 write() 에 시한이 없었다
  (`tools/dev.py` 에 `write_timeout=2`). 멎으면 키코드를 되돌릴 수 없으니 실패 메시지에
  원래 값을 적어 준다.

잰 것 (wish61-he):

| 펌웨어 | 결과 |
|---|---|
| `V260918R1` (안 고침) | 첫 탭에서 멎음, 다시 꽂아야 살아남 |
| 고친 것 | 4번 탭 → 80ms 기다림 4번, CLI 답함, 남은 키 없음. 시험 통과 |

## 굽기 전후로 재는 것

| | 전 (`V260918R1`) | 후 |
|---|---|---|
| keyboard_task avg · max | 2 · 14us | 2 · 10us |
| 125us 초과 | 0 | 0 |
| keysUpdate | 26us | 26us |

Caps 탭 직후에는 keyboard_task max 와 "루프 한 바퀴 max" 가 80ms 대로 찍힌다 — QMK 가
실제로 기다리는 시간이라 맞다.

## 다른 세션에서 집을 수 있는 것

| 할 일 | 하드웨어 | 나오는 것 |
|---|---|---|
| wish60 · wish40 에서 시험 통과 확인 | wish60 · wish40 | 같은 코드라 될 것 |
| 이유를 [10편](../10-qmk.md) 에 옮긴다 | 불필요 | |

## 아직 안 잰 것

- 매크로 지연(`SS_DELAY`)과 키 오버라이드 경로도 같이 풀렸는지 (같은 길이라 코드로는 풀렸다)
- 손으로 누르는 `LT(3, KC_CAPS)` — 시험은 주입으로만 했다
