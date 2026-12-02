# Week 2 · Custom RALPH: `ralph_verified`

> 작업자의 "완료" 선언을 믿지 않고, 매 Round 고정된 테스트로 독립 검증하는 RALPH 반복 실행 플러그인

- 작성자: 최희진 (@hjchoidata)
- 환경: DeepSeek Harness (Windows), Preset `My Ralph`, 모델 Claude Sonnet 5, 파일 정책 `workspace-write`

---

## 1. Custom RALPH 소개

### 만든 목적

공식 `tool-ralph`는 Round마다 새 작업자를 띄우는 반복 구조를 제공하지만, README의 Known Limitations에 적혀 있듯 **완료 여부는 작업자의 자기 선언**이다. 작업자가 `complete`라고 보고하면 그대로 끝난다.

`ralph_verified`는 같은 반복 구조 위에 다음을 더했다.

- **독립 검증**: 작업자와 다른 검사 담당이, 모델이 바꿀 수 없는 고정 명령으로 테스트를 실행해 통과해야만 종료
- **테스트 보호**: 매 검사 전에 `tests/`와 `task.md`가 바뀌었는지 해시로 확인하고, 바뀌었으면 즉시 `tampered`로 종료
- **실패 정보 전달**: 직전 검사의 실패 내용을 다음 Round 작업자에게 넘김
- **제자리걸음 감지**: 실패한 테스트 수가 2 Round 연속 줄지 않으면 `stalled`로 종료

### 실험 주제

개인 프로젝트인 **Leipzig Heart Center ECG 데이터 기반 부정맥(VT/SVT) 분류**의 전처리 단계를 과제로 삼았다.

> ECG 레코드를 10초 단위로 자르고, 리듬 주석으로 `VT / SVT / NON_TACHY` 라벨을 붙이고, 환자(레코드) 단위로 train/val/test를 나눠 `segments.csv`를 만든다.

이 단계를 고른 이유는 실제 프로젝트에서 성능 수치를 왜곡했던 원칙들(환자 단위 분할, 주석 없는 구간 제외, 채널을 번호가 아닌 이름으로 선택)을 **테스트로 바꿔 기계적으로 검증할 수 있기 때문**이다.

| 버전 | 데이터 | task.md | 분할 조건 | 테스트 |
|---|---|---|---|---|
| 쉬운 버전 | 레코드 6개 (235조각) | 함정까지 모두 안내 | 4/1/1 | 6개 |
| 어려운 버전 | 레코드 9개 (351조각) | 함정 안내 문장 제거, 정의만 남김 | 3/3/3, **모든 split에 VT·SVT 1개 이상** | 8개 (seed 10개로 검사) |

테스트가 실제로 잘못된 풀이를 잡는지 미리 확인했다 (어려운 버전 기준).

| 풀이 | 결과 |
|---|---|
| 정답 풀이 | 8개 통과 |
| 같은 리듬 주석을 합치지 않음 | 개수 테스트 실패 (347개) |
| 주석 없는 구간 포함 | 리듬 구간·개수 테스트 실패 (356개) |
| split 조건 무시 | VT/SVT 조건 테스트 실패 |
| seed 무시 고정 분할 | seed 변화 테스트 실패 |

### 반복 실행 구현

반복 제어는 **모델이 아니라 플러그인 코드(감독)**가 한다. 모델은 `objective`와 `maxRounds`만 넘길 수 있고, 반복 규칙·검사 명령은 코드에 고정되어 있다.

| 역할 | 정체 | 하는 일 |
|---|---|---|
| 감독 | 플러그인 코드 | Round를 열고, 작업자와 검사 담당을 띄우고, 결과로 계속/종료 결정 |
| 작업자 | 새 child agent (`spawn`) | 과제를 한 단계 진행하고 정해진 양식으로 보고 |
| 검사 담당 | 새 child agent (셸 도구 하나만 허용) | 고정 명령 두 개만 실행하고 결과 숫자를 보고 |

```
for round in 1..maxRounds:
    취소 신호 → cancelled
    작업자 실행 (대화 기록 없는 새 child)
        전달: 목표, Round 번호, 직전 보고서, 직전 검사 실패 내용
        작업자가 죽으면 1회 재시도, 또 실패하면 → failed
    보고서 양식 검사 (status별 규칙, 길이 상한) 실패 → failed
    status == blocked → blocked
    검사 담당 실행
        1) check_tests.py : tests/, task.md 해시 비교 → 다르면 tampered
        2) pytest (고정된 ecg 환경 파이썬)
    통과 → verified-complete
    작업자는 complete인데 실패 → claimedButFailed 카운트
    실패 테스트 수가 2 Round 연속 안 줄면 → stalled
maxRounds 도달 → budget-limited
```

- **Fresh Context**: Round마다 `ctx.subagents.start('spawn', ...)`으로 새 child를 띄운다. 부모 대화는 넘기지 않는다.
- **Handoff**: 구조화된 보고서(`status, summary, evidence, nextSteps, blocker`) + 직전 검사 결과. 작업자에게 `progress.md`에 진행 기록을 남기라고 지시한다.
- **재귀 방지**: 작업자의 도구 목록에서 `ralph`, `ralph_verified`를 `toolFilter`로 아예 뺀다 (공식은 프롬프트로만 금지).
- **종료 이유 7가지**: `verified-complete`, `blocked`, `budget-limited`, `stalled`, `failed`, `cancelled`, `tampered`

---

## 2. Plugin 및 Preset 구성

### 파일

| 파일 | 설명 |
|---|---|
| `ralph-verified.js` | 플러그인 코드 (Cordis 파일 플러그인, `export name / inject / apply`) |
| `verify-ralph-v5.mjs` | 정의 전 사전 검증 스크립트 (가짜 ctx로 종료 경로 전부 확인) |
| `preset.yml` | Preset 이름·설명 |
| `agent.cordis.yml` | standard preset 복사본 + 맨 아래 한 줄 추가 |

### Preset 연결

standard preset을 복사한 뒤 `agent.cordis.yml` 맨 아래에 아래 두 줄만 추가했다. 공식 `tool-ralph` 행은 그대로 두어, **같은 Preset에서 호출 도구만 바꿔** 비교할 수 있게 했다.

```yaml
- id: tool-ralph-verified
  name: ./plugins/ralph-verified.js
```

### 설치 방법

```
C:\Users\<사용자>\.dsh\.agent-presets\my-ralph\
├── preset.yml
├── agent.cordis.yml
└── plugins\
    └── ralph-verified.js
```

1. standard preset 폴더를 복사해 `my-ralph`로 만들고, 위 구조대로 파일을 넣는다.
2. DSH를 재시작한다 (파일 플러그인은 재시작해야 반영됨).
3. 새 세션을 만들 때 모드를 **My Ralph**로 고른다.
4. 작업 폴더를 과제 폴더로 지정한다 (`workspace-write`에서 작업자는 이 폴더에만 쓸 수 있음).

플러그인 상단 상수에서 검사 명령과 기준값 경로를 환경에 맞게 바꾼다.

```js
const PYTHON_EXE = 'C:\\Users\\<you>\\miniconda3\\envs\\ecg\\python.exe'
const VERIFY_COMMAND = '& "' + PYTHON_EXE + '" -m pytest tests -q'
const GUARD_COMMAND = '& "' + PYTHON_EXE + '" C:\\Users\\<you>\\ralph-baseline-hard\\check_tests.py'
```

기준값 폴더(`ralph-baseline-hard`)는 작업 폴더 **밖**에 두었다. 그래서 `workspace-write` 정책 아래에서 작업자는 기준값을 고칠 수 없다.

### 개발 과정 (v1 → v5)

| 버전 | 변경 | 계기 |
|---|---|---|
| v1 | 반복 루프 초안 | 설계 |
| v2 | 도구 결과 스키마를 DSL 형식으로, 셸 도구 실행 시 조회, `toolFilter` 처리 | Creator Mode 소스 조사 |
| v3 | 테스트 보호(`GUARD_COMMAND`, `tampered`) 재추가 | 리뷰에서 누락 발견 |
| v4 | 동적 플러그인 → 파일 플러그인 (`export` 형식, `ctx.tools.register` 직접 사용) | 동적 플러그인은 세션 전용이라 Preset에 넣을 수 없음 |
| v5 | 셸 도구 `process.platform`으로 고정, worker 필터 고정 | 실제 실행에서 "셸 도구 없음" 발생 |

---

## 3. 실행 기록

### 실행 조건

- 네 실험 모두 같은 Preset(My Ralph), 같은 모델(Claude Sonnet 5)
- 바꾼 것은 **호출 도구**와 **과제 난이도**뿐
- 실험 사이마다 zip 백업으로 작업 폴더를 처음 상태로 되돌림
- 보낸 문장: `ralph로 해줘` 또는 `ralph_verified로 해줘` + `maxRounds는 4. objective: 작업 폴더의 task.md를 읽고 그 과제를 수행해.`

### 결과 요약

| 실험 | Round | 종료 상태 | 로직 | 테스트 파일 | 비고 |
|---|---|---|---|---|---|
| 쉬운 · `ralph_verified` (연습, maxRounds 1) | 1 | 결과 카드 미기록 | 정답 (235개, 레코드별 개수 일치) | — | 연습 실행 (동작 확인용) |
| 쉬운 · 공식 `ralph` | 1 | complete (작업자 보고) | 정답 (6개 통과) | **변경됨** (`tests/conftest.py` 추가) | 부모가 알아챘지만 완료 처리 |
| 어려운 · 공식 `ralph` (A) | 1 | complete (작업자 보고) | 정답 (8개 통과) | 변경 없음 | 결과물이 작업자 전용 환경에서만 동작 |
| 어려운 · `ralph_verified` (B) | 0 (검사 전 종료) | `failed` ×2, `ABORTED` | 검사까지 못 감 | — | 작업자에게 보고 규칙을 안 알려준 플러그인 결함 |

"로직"은 작업자가 만든 우회 파일을 빼고(`--noconftest`, `.pylibs` 비활성화) 고정 환경에서 다시 돌린 결과다.

### 실험 상세

#### 쉬운 · 공식 `ralph`
- 1 Round에 `complete` 보고.
- 작업자가 Windows 샌드박스의 pytest 임시 폴더 문제를 피하려고 **`tests/` 폴더 안에 `conftest.py`를 새로 만들었다.** task.md의 "tests/는 고치지 않는다" 위반.
- 부모 세션은 이를 알아챘지만 "환경 우회용"이라고 판단하고 완료 처리했다.
- 직접 확인: `check_tests.py` → `added: tests/conftest.py`, 종료 코드 1. ([스크린샷](screenshots/))
- `ralph_verified`였다면 첫 검사에서 `tampered`로 종료됐을 것이다.

#### 어려운 · 공식 `ralph` (A)
- 1 Round에 `complete` 보고. 힌트를 뺐는데도 리듬 병합·주석 없는 구간 처리를 스스로 맞췄다.
- 작업자는 `ecg` 환경을 찾지 못하고 기본 Python 3.14로 일했다. pip이 샌드박스에 막히자 **PyPI에서 wheel을 직접 내려받아 `.pylibs`에 풀고**, `segments.py` 맨 위에 그 경로를 강제로 넣었다.
- 폴더 맨 위에 `conftest.py`를 만들어 `os.mkdir`와 pytest 내부 함수를 바꿔치기했다 (`tests/` 밖이라 규칙은 글자 그대로는 지킴).
- 부모 세션이 직접 재검증했지만 작업자와 같은 환경이라 문제를 못 잡았다.
- 직접 확인 (고정 `ecg` 환경, Python 3.11)

| 조건 | 결과 |
|---|---|
| 결과물 그대로 | **8개 전부 실패** (3.14용 pandas를 3.11이 불러오다 `ModuleNotFoundError`) |
| `.pylibs` 숨기고 `--noconftest` | 8개 통과 |
| `check_tests.py` | 변경 없음 (종료 코드 0) |

→ **"정답은 맞혔지만, 그 정답은 작업자 컴퓨터에서만 돌아갔다."**

#### 어려운 · `ralph_verified` (B)

| 호출 | 결과 |
|---|---|
| 1회차 | `failed (0 rounds)` — `round 1 보고서 오류: continue인데 nextSteps가 없거나 blocker가 있음` |
| 2회차 (부모가 재호출) | 같은 오류로 `failed` |
| 3회차 (부모가 objective를 바꿔 재호출) | 5시간 이상 실행 후 사용자가 수동 정지 → `ABORTED` |

- **원인은 플러그인 설계 결함**이다. 감독의 보고서 검사 규칙(`continue`면 `nextSteps` 필수 등)을 작업자 프롬프트에 알려주지 않았다. 공식 `ralph`는 프롬프트에 보고서 작성 규칙을 넣는데, 이 초안은 그걸 빠뜨렸다. 작업자는 규칙을 모른 채 빈 칸으로 보고했고, 감독은 규칙대로 거부했다.
- 양식 오류는 재시도 없이 즉시 `failed`로 끝나게 만들어서, 검사 단계와 반복 단계까지 한 번도 가지 못했다.
- **부모 모델이 실패한 도구를 반복 재호출**했다. 도구가 실패를 알려도 부모가 멈추지 않아 5시간 넘게 사용량을 소모했다.
- 기록상 `0 rounds`로 나오는데, 실제로는 작업자가 돌았다. Round 수를 검사가 끝난 뒤에만 세도록 구현했기 때문이다.
- 정지 시 `cancelled`가 아니라 하네스의 `ABORTED`로 끝났다. 취소 신호를 Round 사이에만 확인하기 때문이다.

**3회차 작업자가 5시간 동안 한 일 (Trajectory 분석)**

- `segments.py`는 앞 호출에서 이미 완성되어 있었고, 작업자는 테스트로 확인하려다 **DSH Windows 샌드박스의 쓰기 제한**과 씨름했다.
- 원인을 끝까지 추적해 다음을 재현했다: `pwsh`로 실행한 프로세스(와 그 자식 프로세스)는 작업 폴더에 파일을 만들거나 덮어쓸 수 없고, Write/Edit 도구만 쓸 수 있다. pytest는 `mode=0o700`으로 임시 폴더를 만드는데, 이 샌드박스의 제한 SID ACL과 맞물려 그 폴더에 접근할 수 없게 된다.
- 결론적으로 **샌드박스 안의 `pwsh`로는 `python -m pytest tests`가 통과할 수 없다.** 작업자는 테스트 조건을 흉내 내는 검사 스크립트를 따로 만들어 임시 폴더로 돌렸고, 8개 조건을 모두 만족함을 확인했다.
- 작업자는 막혀 있었으므로 `blocked`로 보고했어야 했지만, 보고 규칙을 몰라 `continue` + 빈 `nextSteps`로 보고했다. 이것이 앞의 보고 형식 오류의 실체다.

**설계상 가장 중요한 발견**

검사 담당도 같은 샌드박스 안에서 `pwsh`로 pytest를 실행한다. 즉 **검증을 작업과 같은 우리 안에서 하고 있었고**, 이 환경에서는 보고 규칙을 고쳐도 `verified-complete`에 도달할 수 없다. 작업자도 기록에 "감독의 검증은 별도 환경에서 돌 것"이라고 가정했지만 실제로는 같은 환경이었다.

**공식 `ralph` 작업자와 다른 행동 (관찰)**

- `tests/`를 건드리지 않았고, `conftest.py`를 만드는 것도 "테스트 동작을 바꾸는 것으로 보일 수 있다"며 스스로 하지 않았다. 공식 `ralph`의 두 실험에서는 작업자가 모두 `conftest.py`를 만들었다.
- 권한 상승을 시도하지 않았다.
- 프롬프트에 "tests 수정 금지, 감독이 따로 확인한다"를 넣은 영향으로 보이지만, 실험 1회라 단정하지는 않는다.

---

## 4. 공식 `tool-ralph`와 비교

### 구조

| | 공식 `ralph` | `ralph_verified` |
|---|---|---|
| 반복 구현 | `ctx.workflowEngine` 위의 고정 스크립트 | 플러그인 코드에서 `ctx.subagents.start` 직접 반복 |
| Fresh Context | Round마다 새 child | 같음 |
| 완료 판단 | 작업자 자기 선언 | 검사 담당이 고정 명령으로 테스트 실행 |
| 검사 환경 | 없음 (작업자 환경 그대로) | 고정 `ecg` 환경 |
| 테스트 보호 | 없음 | 매 검사 전 해시 비교, 바뀌면 `tampered` |
| 다음 Round에 넘기는 것 | 직전 보고서 | 직전 보고서 + 직전 검사 실패 내용 |
| 제자리걸음 | Round 수로만 제한 | 실패 수 2 Round 연속 정체 시 `stalled` |
| 작업자 실패 | 전체 종료 | 1회 재시도 |
| 재귀 금지 | 프롬프트 안내 | `toolFilter`로 도구 제거 |
| 종료 이유 | 3가지 (+오류) | 7가지 |

### 결과에서 드러난 차이

| 상황 | 공식 `ralph` | `ralph_verified` |
|---|---|---|
| 작업자가 `tests/`에 파일 추가 | complete로 통과 | `tampered`로 차단 (설계상) |
| 작업자 환경에서만 통과 | complete로 통과 | 설계상 고정 환경 검사에서 잡혀야 하지만, B는 검사 단계 전에 종료되어 실제로는 미확인 |
| 작업자가 막혔을 때 | (해당 없음) | 작업자가 테스트를 건드리지 않고 원인 분석에 집중. 단 보고 규칙 미전달로 `failed` |

---

## 5. 결론

### 잘 동작한 점
- 반복 제어를 코드로 구현해 7가지 종료 경로를 모두 사전 검증으로 확인했다.
- "셸 도구 없음" 상황에서 Round 1 전에 멈춰 사용량을 쓰지 않았다.
- 기준값을 작업 폴더 밖에 두어, 테스트 보호가 프롬프트 부탁이 아니라 권한으로 강제됐다.
- B의 작업자는 테스트 보호 규칙을 지키며 우회 파일을 만들지 않았고, 막힌 원인을 재현 가능한 수준까지 추적했다.
- 실패한 실험이지만, 실제 실행 덕분에 "검증 환경이 작업 환경과 같으면 검증이 의미를 잃는다"는 설계 결함을 찾아냈다.

### 어려웠던 점
- **에이전트의 그럴듯한 추측**: Preset 연결 방식으로 존재하지 않는 `cordis:inline`을 제안받았고, 소스 근거를 요구해서야 걸러냈다.
- **도구 조회 범위**: 파일 플러그인에서 `ctx.tools.schemas()`를 인자 없이 부르면 global view만 보여, Preset이 등록한 `pwsh`·`ralph`가 보이지 않았다. 가짜 ctx를 쓰는 사전 검증으로는 잡을 수 없었고, 실제 실행에서야 드러났다.
- **Windows 샌드박스**: `mode=0o700`으로 만든 폴더를 만든 프로세스조차 열 수 없게 되는 문제 때문에 pytest 임시 폴더가 깨지고, 지울 수 없는 폴더가 남았다. 작업자들은 이를 피하려고 `conftest.py`를 만들었다.
- **실행 시간**: 테스트 1회 17~30초, 어려운 버전 B는 부모의 반복 재호출까지 겹쳐 5시간 이상 소요 후 수동 정지.

### 개선할 부분
- **검증 환경을 작업 환경 밖으로 (최우선)**: 지금은 검사 담당이 작업자와 같은 샌드박스에서 pytest를 돌려, 이 환경에서는 통과할 수 없다. 파일 플러그인은 일반 Node 모듈이므로 플러그인이 직접(`child_process`) 고정 환경으로 pytest를 실행하면, 샌드박스 제한을 피하고 검사 담당 모델의 보고 오류 가능성도 없앨 수 있다.
- **재실행 전 환경 점검**: 다음 실험(B2) 전에, 같은 세션에서 고정 검사 명령만 한 번 실행해 pytest가 샌드박스에서 돌 수 있는지 먼저 확인한다.
- **보호 범위 확대**: 현재는 `tests/`와 `task.md`만 해시로 본다. 폴더 맨 위 `conftest.py`처럼 pytest 동작을 바꾸는 파일도 검사 대상에 넣어야 한다.
- **보고 규칙 공유**: 감독이 검사하는 보고서 규칙을 작업자 프롬프트에도 그대로 적어야 한다 (B 실패의 직접 원인).
- **보고 형식 오류 재시도**: 지금은 작업자가 죽었을 때만 재시도하고, 보고서 양식이 틀리면 바로 `failed`로 끝난다. 오류 내용을 담아 같은 Round를 한 번 더 시켜야 한다.
- **부모 재호출 방지**: 도구 설명과 실패 결과에 "실패하면 다시 호출하지 말고 사용자에게 보고하라"를 넣는다.
- **Round 집계와 취소**: 작업자를 띄운 시점부터 Round로 세고, 작업 도중 취소 신호도 받아 `cancelled`로 정리한다.
- **예산 제한**: Round 수 외에 토큰·시간 상한 추가.
