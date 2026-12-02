# Week 3 · Plugin Grouping & Service Isolation

- 작성자: 최희진 (@hjchoidata)
- 환경: DeepSeek Harness (Windows, 소스 실행 `study/npx-0.1.5-rc.3`), 모델 Claude Sonnet 5, 파일 정책 `workspace-write`
- Preset: `Week3 Lab` (standard 복사본 + ECG 도구 그룹)

---

## 1. 만든 Plugin

2주차에 만든 ECG 전처리 과제(`segments.csv`)와 이어지는 검사 도구 두 개를 만들었다. 둘 다 셸을 쓰지 않고 `node:fs`로 파일을 직접 읽는다. 2주차에 Windows 샌드박스에서 셸로 실행한 프로그램이 파일을 제대로 다루지 못해 큰 시간을 잃었기 때문이다.

| Plugin | 등록하는 Tool | 역할 |
|---|---|---|
| `ecg-record-info` | `ecg_record_info` | WFDB 헤더(`.hea`)를 읽어 샘플링 주파수, 길이, 채널 이름, II 유도 유무를 알려준다 |
| `segments-check` | `segments_check` | `segments.csv`가 전처리 규칙(열 순서, 조각 길이 9770, 라벨 3종, split 3종, **레코드 단위 분할**)을 지키는지 검사하고 split별 라벨 개수를 센다 |

공통 설계
- 파일 플러그인 형식 (`export name / inject / apply`), `inject: ['tools']`만 사용
- 경로는 **절대 경로만** 받고, 레코드 이름은 영문·숫자·`_`만 허용 (`../etc` 같은 입력 거부)

> 사전 확인 (Creator Mode, 소스 근거): Preset 폴더의 파일 플러그인에서 `node:fs` 같은 Node 내장 모듈은 import할 수 있다 (`packages/preset/agent-presets/src/mount.ts` 72-104). 2주차에 `@deepseek-ai/*` 패키지 import가 안 됐던 것은 패키지 이름이 Preset 폴더 기준으로 해석되기 때문이고, 내장 모듈은 그 처리가 필요 없다.

### 사전 검증 (`config/smoke-test.mjs`)

가짜 `ctx`로 두 Plugin을 등록·실행했다.

| 입력 | 결과 |
|---|---|
| 정상 `.hea` | 채널·샘플링 주파수 정상 추출 |
| 정상 CSV | 5개 규칙 전부 통과 |
| 틀린 CSV (길이 9000, 라벨 `AFIB`, 한 레코드가 train/test 양쪽) | 길이·라벨·분할 3개 규칙에서 정확히 실패 |
| 상대 경로 / `../etc` | 거부 |

---

## 2. Group 및 Preset 구성

### 파일 배치

```
C:\Users\<you>\.dsh\.agent-presets\week3-lab\
├── preset.yml
├── agent.cordis.yml      (standard 복사 + 아래 그룹 블록)
└── plugins\
    ├── ecg-record-info.js
    └── segments-check.js
```

### Group 블록 (`agent.cordis.yml` 맨 아래)

```yaml
- id: ecg-tools-group
  name: cordis:group
  group: true
  config:
    - id: ecg-record-info
      name: ./plugins/ecg-record-info.js
    - id: segments-check
      name: ./plugins/segments-check.js
```

### 설치 방법
1. standard preset 복사본을 다시 복사해 `week3-lab` 폴더를 만든다 (2주차 `ralph_verified`가 섞이지 않도록 `my-ralph`가 아닌 깨끗한 복사본에서 시작)
2. `preset.yml` 이름 변경, `agent.cordis.yml` 맨 아래에 그룹 블록 추가, `plugins/`에 두 파일 배치
3. DSH 재시작 (`pnpm dsh web`) → 새 세션을 **Week3 Lab** 모드로 연다

---

## 3. 실행 결과

### 하나의 Agent에서 두 Plugin 호출

보낸 문장:
```
ecg_record_info로 C:\Users\<you>\ralph-test-hard\data의 x108 정보를 확인하고,
segments_check로 C:\Users\<you>\ralph-results\A-hard-official\segments.csv를 검사해줘.
```

**`ecg_record_info` (x108)**
- 977 Hz, 1,475,135 샘플 (약 1509.9초)
- 채널 14개: I, II, III, aVR, aVL, aVF, V1~V6, ABL12, RVA12
- II 유도 있음

**`segments_check` (2주차 실험 A 결과물)**
- 351행, 레코드 9개, 5개 규칙 전부 통과

| split | VT | SVT | NON_TACHY |
|---|---|---|---|
| train | 20 | 25 | 118 |
| val | 13 | 17 | 79 |
| test | 9 | 19 | 51 |

2주차 정답 풀이의 레코드별 조각 수로 직접 맞춰봤을 때 split별 개수가 모두 일치했다. 세 split 모두 VT와 SVT를 1개 이상 포함한다.

### 구성 비교 실험

같은 문장, 같은 모델로 구성만 바꿔 실행했다. 매번 DSH 재시작 후 **새 세션**에서 확인했다 (Preset 수정은 새로 만든 Agent부터 적용된다).

| 구성 | 도구 목록 | 실행 결과 |
|---|---|---|
| ① 그룹으로 등록 | 두 Tool 있음 | 정상 |
| ② 그룹에 `disabled: true` | **두 Tool 함께 사라짐**, 나머지 도구는 그대로 | — |
| ③ 그룹 없이 개별 등록 | 두 Tool 있음 | ①과 동일 |
| ④ 그룹 + `isolate: { shell: true }` | 두 Tool 있음 | ①과 숫자까지 동일 |

**의도치 않은 실험**: ② 과정에서 `disabled: true`를 처음에 위쪽 `planning`(plan mode) 그룹에 잘못 넣었다. 그러자 ECG 도구는 그대로 있고 **`exit_plan_mode`만 사라졌다.** 이걸 바로잡자 `exit_plan_mode`가 돌아오고 ECG 도구가 사라졌다. 결과적으로 "`disabled` 한 줄은 정확히 그 그룹 안의 도구만 켜고 끈다"를 두 그룹으로 두 번 확인했다.

---

## 4. 알게 된 점

### Group으로 묶기 vs 개별 등록
- **실행은 똑같다** (①과 ③). `group: true`는 Plugin을 묶는 설정일 뿐, Tool 동작이나 Service를 바꾸지 않는다.
- 차이는 **관리**다. 그룹은 `disabled` 한 줄로 관련 도구를 한꺼번에 켜고 끌 수 있다 (②). 개별 등록이면 줄마다 따로 꺼야 한다.
- 그룹 안 Plugin이 `ctx.tools`로 등록한 Tool도 세션 목록에 그대로 보인다. standard preset의 `delegation` 그룹(isolate 포함) 안에 있는 `ralph`, `workflow`가 세션에 보이는 것과 같은 원리다 (`vendor/loader/src/config/group.ts` 116-128).

### 어려웠던 점
- **YAML 위치 실수**: `agent.cordis.yml`에 `group: true`가 여러 번 나와서 `disabled`를 엉뚱한 그룹에 넣었다. 도구 목록 전체를 비교해서야 `exit_plan_mode`가 사라진 것을 발견했다.
- **모델에게 도구 목록을 말로 나열시키면 빠질 수 있다**: ④에서 `ask_user_question`이 목록에서 빠져 보였지만, 파일에는 그대로 있었다. 확인은 직접 호출하거나 철자로 전체를 나열시킨 뒤 비교해야 정확하다.
- **실행 명령 혼동**: `--profile` 옵션은 `pnpm dsh plugin` 명령용이고 `pnpm dsh web`에는 없다.

---

## 5. isolate 설계 (Task 4)

### 공유: 현재 두 Plugin이 함께 쓰는 Service

**`tools` 하나뿐이다.** 두 Plugin은 `inject: ['tools']`만 선언하고, 셸(`shell`)이나 직접 만든 Service를 쓰지 않는다. 파일은 Plugin 코드가 `node:fs`로 직접 읽는다.

### 결론: 현재 구성에서는 격리할 필요가 없다

실험 ④가 근거다. 그룹에 `isolate: { shell: true }`를 걸어도 결과가 숫자까지 같았다. 두 Plugin이 `shell`을 쓰지 않으니 분리해도 영향이 없다. `isolate`는 Service를 **어디서 찾을지**(참조 범위)를 나누는 것이고, 그 Service를 쓰지 않는 Plugin에게는 아무 효과가 없다.

반대로, 이 그룹에 셸을 쓰는 Plugin이 있었다면 그룹 안에 셸 Provider가 없어서 실패했을 것이다. `isolate`를 걸면 Provider와 Consumer를 같은 그룹에 함께 배치해야 한다.

### 분리 대상: 여러 Group을 운용한다면 `shell`

2주차 `ralph_verified` 실험이 이 설계의 출발점이다.

- 2주차에는 작업자와 검사 담당이 **같은 셸, 같은 샌드박스 정책**을 썼다.
- 작업 환경(Windows 샌드박스)에서 pytest가 임시 폴더를 만들지 못하자, 검사 담당도 똑같이 막혔다. 검증을 작업과 같은 우리 안에서 하고 있었던 셈이고, 그래서 "검증 완료"에 도달할 수 없었다.

**공유할 때 생기는 문제**
- 작업자가 막히는 환경 제약을 검사 담당도 그대로 물려받는다
- 작업자에게 필요한 넓은 쓰기 권한을 검사 담당도 갖게 되어, 검사 쪽이 테스트 파일을 바꿀 수 있는 경로가 생긴다

**분리했을 때 이점**
- 그룹마다 다른 셸 Provider를 둘 수 있다 (작업자는 `workspace-write`, 검사는 테스트 파일 읽기 전용 등)
- 검사 환경을 작업 환경과 독립적으로 고정할 수 있다

### 구성 (Provider·Consumer 배치)

```yaml
# 작업 그룹: 작업 폴더 쓰기 가능한 셸
- id: work-group
  name: cordis:group
  group: true
  isolate:
    shell: true
  config:
    - name: '@deepseek-ai/dsh-bash-sandbox'   # Shell Provider
    - name: ./plugins/worker-tools.js          # Shell Consumer

# 검사 그룹: 별도 셸, 별도 정책
- id: verify-group
  name: cordis:group
  group: true
  isolate:
    shell: true
  config:
    - name: '@deepseek-ai/dsh-bash-sandbox'   # Shell Provider (그룹 전용 인스턴스)
    - name: ./plugins/verifier.js              # Shell Consumer
```

- 키 이름은 Plugin 이름이 아니라 **Service 이름** `shell`이다 (`packages/shell/shell/src/index.ts` 64-67, `super(ctx, 'shell')`).
- `dsh-bash-sandbox`는 `subprocess`, `sandbox`, `sandboxPolicy` Service를 필요로 한다 (`packages/shell/bash-sandbox/src/index.ts` 45-46). 두 그룹의 파일 권한을 다르게 하려면 `sandboxPolicy`도 그룹별로 분리해야 한다.

### isolate와 Sandbox는 다른 기능이다

이번 Plugin에서 직접 확인한 점이다. 세션 작업 폴더는 `ralph-test-hard`였지만, `segments_check`는 작업 폴더 **밖**의 `ralph-results` 폴더 파일을 읽었다. Plugin 코드는 샌드박스 밖(호스트)에서 실행되므로 Sandbox Policy가 적용되지 않는다.

- 장점: 2주차처럼 샌드박스 제약에 막히지 않는다. 2주차 개선안("검사를 Plugin 코드가 샌드박스 밖에서 직접 실행")이 실제로 가능하다는 근거다.
- 위험: Tool이 사용자 권한으로 어떤 파일이든 읽을 수 있다. 그래서 경로 검사(절대 경로, 레코드 이름 형식)를 Plugin 코드 안에 직접 넣었다.

즉 `isolate`는 Service 참조 범위를, Sandbox는 셸로 실행한 프로세스의 파일 권한을 나눌 뿐이고, **Plugin 코드 자체의 파일 접근은 둘 다 막지 않는다.**

---

## 6. 선택 과제 (Task 5)

이번에는 진행하지 않았다. 2주차에 같은 Windows 샌드박스에서 pytest·pip이 임시 폴더를 만들지 못하는 문제로 5시간 이상을 소모했고, OpenAI Codex의 Windows 샌드박스에서도 같은 증상이 보고되어 있다 ([OpenAI 커뮤니티](https://community.openai.com/t/windows-permissions-issue-codex-agent-cannot-run-pytest-if-tests-write-temp-files/1372301)). 위 설계(그룹별 `shell` + `sandboxPolicy` 분리)를 다음 실험 과제로 남긴다.

---

## 제출 파일

```
workspace/week3/hjchoidata/
├── README.md
├── plugins/
│   ├── ecg-record-info.js
│   └── segments-check.js
└── config/
    ├── preset.yml
    ├── agent.cordis.group.yml   # 추가한 그룹 블록
    └── smoke-test.mjs           # 사전 검증 스크립트
```
