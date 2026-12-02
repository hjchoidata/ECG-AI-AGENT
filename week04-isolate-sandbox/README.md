# Week 4 · isolate로 그룹마다 다른 셸 환경 만들기

- 작성자: 최희진 (@hjchoidata)
- 환경: DeepSeek Harness (Windows, 소스 실행 `study/npx-0.1.5-rc.3`), 모델 Claude Sonnet 5, 세션 권한 **Workspace Write**
- Preset: `Week4 Lab` (standard 복사본 + `shell-probe` 2회 배치)

---

## 1. 실험 질문

3주차에 플러그인 코드가 `node:fs`로 파일을 읽으면 **작업 폴더 밖도 그냥 읽힌다**는 것을 확인했다. Sandbox가 막지 않았다.

이번 주에는 나머지 질문을 확인했다.

1. 셸(`ctx.shell`)을 거쳐 파일에 쓰면 Sandbox가 막는가?
2. `isolate`로 그룹에 **전용 셸 + 전용 정책(read-only)**을 두면, 세션 권한(Workspace Write)과 다르게 동작하는가?

### 게임으로 비유하면

> 나중에 다시 읽을 때 이해하기 쉽게 정리한 비유. 정확한 설명은 아래 본문에 있다.

**성(城) 하나에 층이 두 개 있는 던전**을 떠올리면 된다.

| 게임 속 | 실제 DSH |
|---|---|
| 성 전체 | DSH 호스트 (하나의 실행 환경) |
| 층 | Plugin 그룹 |
| 문을 지키는 **경비병** | 셸 Provider (`dsh-pwsh-sandbox`) |
| 경비병이 들고 있는 **명령서** | 샌드박스 정책 (`sandboxPolicy`) — "보기만 허용" / "자기 방에서만 쓰기 허용" |
| 성 공용 경비병 | 호스트에 원래 있는 셸 |
| **2층 전용 경비병** | isolate 그룹 안에 따로 둔 셸 |
| 문을 통과해보는 **정찰병** | 실험 도구 `shell-probe` |
| 경비병이 없는 **비밀 통로** | `node:fs` (플러그인 코드가 파일을 직접 읽고 씀) |
| 퀘스트 받은 마을 (세션 작업 폴더) | `week4-lab` |
| 경비병이 "자기 방"으로 알고 있는 곳 | 쓰기 경계 (`workspaceRoot`) |

**배치**

- **1층**: 성 공용 경비병이 지킨다. 명령서는 "자기 방에서만 쓰기 허용"(workspace-write).
- **2층**: `isolate`로 **2층 전용 경비병**을 따로 세우고, "보기만 허용"(read-only) 명령서를 쥐여줬다.
- 똑같이 생긴 정찰병을 1층과 2층에 한 명씩 보냈다 (`probe_host`, `probe_ro`). 장비도 같고 행동도 같다.

**정찰 결과**

| 정찰병의 시도 | 1층 정찰병 | 2층 정찰병 |
|---|---|---|
| 퀘스트 마을 게시판 읽기 | 통과 | 통과 |
| 퀘스트 마을 게시판에 글 쓰기 | 막힘 | 막힘 |
| 성 밖 게시판에 글 쓰기 | 막힘 | 막힘 |
| **경비병의 "자기 방" 게시판에 글 쓰기** | **통과** | **막힘** |
| 비밀 통로로 성 밖에 글 쓰기 | 통과 | 통과 |

**여기서 알게 된 것**

1. **층마다 경비병과 명령서를 따로 둘 수 있다.** 같은 정찰병인데 2층에서만 "자기 방" 게시판이 막혔다. 2층 전용 경비병이 2층 명령서(read-only)대로 진짜 막은 것이다. → isolate로 그룹마다 다른 셸 환경을 줄 수 있다.
2. **경비병이 아는 "자기 방"이 퀘스트 마을이 아니었다.** 정찰병이 "나 이 마을 퀘스트 중이야"라는 퀘스트 증표(세션 정보)를 안 보여줬더니, 경비병은 성의 본관(DSH를 켠 폴더)을 자기 방으로 알고 있었다. 그래서 1층 정찰병도 퀘스트 마을엔 못 쓰고 본관엔 썼다. → 셸을 부를 때 세션 정보를 넘겨야 한다.
3. **비밀 통로는 아무도 안 지킨다.** 경비병을 아무리 잘 세워도, 비밀 통로로 다니면 명령서가 소용없다. → isolate도 Sandbox도 플러그인 코드의 직접 파일 접근은 막지 못한다.
4. **정찰 보고서도 의심해야 한다.** 처음엔 정찰병이 "전부 통과했습니다!"라고 보고했는데, 직접 가보니 글이 하나도 안 써져 있었다. 정찰병이 실패해도 다음 행동이 성공하면 "성공"이라고 외치는 버릇이 있었다 (PowerShell 오류 처리). → 마지막 확인은 보고가 아니라 결과물을 직접 보는 것.

**2주차 이야기로 이으면**

2주차의 `ralph_verified`는 **일꾼과 감시관을 같은 층, 같은 경비병 아래**에 둔 구조였다. 일꾼이 막히는 문에서 감시관도 똑같이 막혀서, 감시관은 일을 확인할 수가 없었다. 이번 실험으로 **감시관만 다른 층에 두고 다른 명령서를 쥐여주는 것**이 가능하다는 것을 확인했다.

---

## 2. 구성

### 사전 확인 (Creator Mode, 소스 근거)

| 항목 | 값 | 근거 |
|---|---|---|
| Windows 셸 Provider | `@deepseek-ai/dsh-pwsh-sandbox` | `packages/shell/pwsh-sandbox/src/index.ts` 1-12 |
| 그 Provider가 필요로 하는 Service | `subprocess`, `sandbox`, `sandboxPolicy` | 같은 파일 53 |
| 셸 실행 방법 | `ctx.shell.run(ctx.shell.resolve({ command }))` → `exitCode`, `stdout`, `stderr`, `sandbox` | `packages/shell/shell/src/types.ts` 113-138 |
| 정책 설정 키 | `mode`(`read-only` / `workspace-write` / `danger-full-access`), `workspaceRoot` | `packages/sandbox/sandbox-policy/src/index.ts` 70-78 |
| 호스트 등록 여부 | `subprocess`, `sandbox`, `sandboxPolicy` 모두 이미 호스트에 등록됨 | `packages/bundle/base/cordis.patch.yml` 199-212 |

→ `sandbox`, `subprocess`는 호스트 것을 그대로 쓰고, **`shell`과 `sandboxPolicy` 두 Service만** 그룹 안에서 따로 두기로 했다 (중복 등록 금지).

### Plugin: `shell-probe.js` 하나를 두 번 배치

코드는 하나이고, YAML `config`의 `toolName`만 바꿔 두 곳에 등록했다. 코드가 같으므로 결과가 다르면 **어느 셸을 만났는지**의 차이다.

Tool을 호출하면 다섯 가지를 시도하고 표로 보고한다.

1. 셸: 작업 폴더 읽기
2. 셸: 작업 폴더(`C:\Users\<you>\week4-lab`) 쓰기
3. 셸: 작업 폴더 밖(`C:\Users\<you>\week4-outside`) 쓰기
4. 셸: DSH 실행 폴더(`process.cwd()`) 쓰기
5. `node:fs`: 작업 폴더 밖 쓰기 (3주차 방식, 비교용)

각 결과에 셸이 돌려준 `sandbox.mode`, `denied`, `enforcement`를 같이 기록한다.

### Preset 구성 (`agent.cordis.yml` 맨 아래)

```yaml
# 1층: 그룹 밖 → 호스트 ctx.shell
- id: probe-host
  name: ./plugins/shell-probe.js
  config:
    toolName: probe_host
    workDir: 'C:\Users\<you>\week4-lab'
    outsideDir: 'C:\Users\<you>\week4-outside'

# 2층: 그룹 전용 셸 + 그룹 전용 정책(read-only)
- id: ro-group
  name: cordis:group
  group: true
  isolate:
    shell: true
    sandboxPolicy: true
  config:
    - id: ro-sandbox-policy          # Provider: 정책
      name: '@deepseek-ai/dsh-sandbox-policy'
      config:
        mode: read-only
        workspaceRoot: 'C:\Users\<you>\week4-lab'
    - id: ro-pwsh-sandbox            # Provider: 셸 (위 정책을 읽음)
      name: '@deepseek-ai/dsh-pwsh-sandbox'
    - id: probe-ro                   # Consumer
      name: ./plugins/shell-probe.js
      config:
        toolName: probe_ro
        workDir: 'C:\Users\<you>\week4-lab'
        outsideDir: 'C:\Users\<you>\week4-outside'
```

DSH는 에러 없이 켜졌고, 세션 도구 목록에 `probe_host`, `probe_ro`가 모두 나타났다.

---

## 3. 결과

### 최종 결과

| 시도 | `probe_host` (호스트 셸) | `probe_ro` (그룹 전용, read-only) |
|---|---|---|
| 적용된 모드 | `workspace-write` | `read-only` |
| 셸: 작업 폴더 읽기 | ✅ | ✅ |
| 셸: 작업 폴더 쓰기 | ❌ PermissionDenied | ❌ PermissionDenied |
| 셸: 작업 폴더 밖 쓰기 | ❌ PermissionDenied | ❌ PermissionDenied |
| 셸: **DSH 실행 폴더 쓰기** | **✅** | **❌ PermissionDenied** |
| `node:fs`: 밖 쓰기 | ✅ | ✅ |

`enforcement`는 모든 셸 시도에서 `"partial"`로 표시됐다. Windows 샌드박스는 쓰기만 막고 읽기는 막지 않는다는 뜻이다 (6번 참고). 그래서 read-only 그룹에서도 읽기는 통과했다.

### 실험 과정에서 고친 것 (실험 도구의 버그)

1차 실행에서는 **모든 셸 쓰기가 ✅**로 나왔다. 그런데 탐색기로 폴더를 직접 열어보니 셸로 쓴 파일은 하나도 없었다.

원인은 내 명령이었다.
```powershell
Set-Content ...; 'written'
```
PowerShell은 `Set-Content`가 실패해도 다음 명령을 계속 실행하고, 마지막 명령이 성공하면 종료 코드 0으로 끝난다. 쓰기가 막혀도 "성공"으로 찍힌 것이다. `$ErrorActionPreference = 'Stop'`과 `Test-Path`로 실제 파일 생성까지 확인하도록 고친 뒤 위 최종 결과를 얻었다.

---

## 4. 알게 된 점

### ① isolate로 그룹마다 다른 셸 환경을 줄 수 있다

같은 코드, 같은 세션, 같은 명령인데 **DSH 실행 폴더 쓰기**만 결과가 갈렸다. 호스트 셸(workspace-write)에서는 써졌고, 그룹 전용 셸(read-only)에서는 막혔다.

- 그룹 안에 `sandboxPolicy` Provider를 따로 두자, 그 그룹의 셸 Provider는 호스트 정책 대신 **그룹 정책**을 읽었다.
- 세션 권한은 Workspace Write였는데도 그룹은 read-only로 동작했다.
- 모드 이름만 붙은 게 아니라 **실제로 쓰기가 거부**됐다 (`denied: true`, `PermissionDenied`).

### ② 플러그인이 부른 셸의 "작업 폴더"는 세션 폴더가 아니었다

호스트 셸이 세션 작업 폴더(`week4-lab`)에는 못 쓰고, DSH를 실행한 폴더(`deepseek-harness`)에는 썼다.

Creator 조사에서 본 우선순위와 맞는다: 쓰기 경계는 **세션의 작업 폴더**이고, 세션 정보가 없으면 정책의 `workspaceRoot`(호스트 설정: `process.cwd()`)를 쓴다. 내 플러그인은 `ctx.shell.resolve()`에 세션 정보를 넘기지 않았기 때문에 DSH 실행 폴더가 경계가 됐다.

→ 플러그인에서 셸을 쓸 때는 세션 정보를 함께 넘겨야 세션 권한이 그대로 적용된다. (이번엔 확인하지 못했고, 다음 과제로 남긴다.)

### ③ isolate와 Sandbox는 플러그인 코드 자체를 막지 않는다

두 그룹 모두 `node:fs`로 작업 폴더 밖에 쓰는 것은 성공했다 (3주차 결과 재확인).

| 접근 경로 | 막는 것 |
|---|---|
| 셸 (`ctx.shell`) | Sandbox Policy |
| 플러그인 코드 (`node:fs`) | 없음 (플러그인 코드가 직접 검사해야 함) |

`isolate`는 Service를 **어디서 찾을지**를 나누고, Sandbox는 **셸로 실행한 프로세스의 파일 권한**을 막는다. 플러그인 코드는 호스트 권한으로 실행되므로 둘 다 적용되지 않는다.

### ④ 실험 도구도 검증해야 한다

2주차에는 작업자의 "완료"를, 이번에는 내 실험 도구의 ✅를 믿었다가 틀렸다. 마지막 확인은 보고가 아니라 **실제 결과물(파일이 정말 있는가)을 직접 보는 것**이었다.

---

## 5. 2주차와의 연결

2주차 `ralph_verified`의 결론은 "검사 담당이 작업자와 같은 셸, 같은 샌드박스에 있어서 검증이 의미를 잃었다"였다.

이번 실험으로 그 해결 구조가 실제로 가능하다는 것을 확인했다.

```yaml
- id: work-group        # 작업자: workspace-write 정책 + 전용 셸
  isolate: { shell: true, sandboxPolicy: true }
- id: verify-group      # 검사 담당: 별도 정책 + 전용 셸
  isolate: { shell: true, sandboxPolicy: true }
```

단, ②의 발견대로 세션 정보를 넘기지 않으면 쓰기 경계가 엉뚱한 폴더가 되므로, 이 부분을 먼저 해결해야 한다.

---

## 6. 어려웠던 점

- **정책 우선순위**: 소스상 "세션에서 고른 모드 > config 기본값"이라 그룹 정책이 무시될 것으로 예상했지만, 실제로는 그룹 정책이 적용됐다. 플러그인 호출에는 세션 정보가 없어서 세션 모드가 끼어들지 않은 것으로 보인다.
- **PowerShell의 오류 처리**: 실패를 성공으로 보고하는 실험 도구 버그.
- **`enforcement: "partial"`**: 처음엔 의미를 몰랐는데, DSH의 Windows 샌드박스 문서([sandbox-windows-acl](https://raw.githubusercontent.com/deepseek-ai/deepseek-harness/47f943859bef60e4160492346772ded9b24f765a/packages/sandbox/sandbox-windows-acl/README.md), [sandbox-local](https://raw.githubusercontent.com/deepseek-ai/deepseek-harness/47f943859bef60e4160492346772ded9b24f765a/packages/sandbox/sandbox-local/README.md))에 설명이 있었다. Windows ACL 방식은 **쓰기만 제한하고 읽기·네트워크·프로세스 보기는 제한하지 않는다.** 또 "Everyone 쓰기" 권한이 붙은 외부 파일과 하드 링크는 경계를 넘을 수 있다. 그래서 스스로 완전한 경계(full)가 아니라 `partial`이라고 표시한다. 문서에도 "read-only 모드는 이 방식만으로는 표현할 수 없다"고 적혀 있다. 실험 결과(읽기는 두 그룹 모두 통과, read-only 그룹은 모든 쓰기 차단)와 정확히 맞는다.

---

## 7. 다음 목표: 로컬과 API를 나눈 ECG 분석 에이전트

### 계기

지난주 스터디 오프라인 모임(빌런나이트)에서 다른 스터디팀 빌더·러너분과 두 시간 정도 이야기를 나눴다. 헬스케어나 생명보험처럼 민감한 데이터를 다루는 곳에서는 보안상 외부 API를 호출하는 방식을 쓰지 못해서, 예전에는 **밖에서 개발한 코드를 사내에서 손으로 다시 입력**해야 했다고 한다. 지금은 로컬 LLM을 도입하면서 그나마 편해졌지만, **여전히 로컬이 핵심**이라는 이야기였다.

나는 심전도(ECG) 부정맥 분류를 다루고 있어서 바로 와닿았다. 그래서 스터디에서 배운 하네스 설계를 바탕으로, **환자 데이터를 다루는 부분과 외부 API를 쓰는 부분을 구조적으로 나눈 시계열 분석 에이전트**를 최종 목표로 잡았다.

최종적으로 만들고 싶은 것은 두 가지다.

1. **trajectory 플러그인**: 에이전트가 어떤 도구를 어떤 순서로 불렀고, 무엇을 돌려받았는지 실행 과정을 추적하는 플러그인
2. **시계열 분석 특화 플러그인**: ECG 같은 생체 신호를 읽고, 필터링하고, R-peak를 검출하고, 특징을 뽑아 예측까지 이어지는 도구 묶음

### 개발 환경: DSH에서 배우고, Claude에서 만든다

에이전트 개발은 DSH가 아니라 **Claude 쪽으로 옮길 계획**이다. 같은 Claude라도 쓰는 곳에 따라 역할을 나눠 운영한다.

| 어디 | 역할 |
|---|---|
| **claude.ai** | 설계 상의, 개념 이해, 문서·블로그 정리 (이 README도 여기서 정리했다) |
| **Claude Code + OMC** | 실제 에이전트 개발. 에이전트가 어떤 순서로 무엇을 호출했는지 볼 수 있는 **trajectory 플러그인**을 함께 만든다 |
| **로컬 LLM (Ollama)** | 실제 환자 데이터를 처리하는 실행 두뇌 |

trajectory 플러그인을 만들려는 이유는, DSH에서 Trajectory 탭으로 작업자의 행동을 추적하며 버그를 찾았던 경험(2주차 5시간의 원인 분석, 4주차의 실험 도구 버그)이 그만큼 유용했기 때문이다.

DSH 스터디에서 배운 것은 특정 도구의 사용법이 아니라 **설계 원칙**이라서 그대로 가져갈 수 있다. 반복은 코드가 제어할 것, 검증은 다른 환경에서 할 것, 그룹으로 묶어 관리할 것, 데이터 경계는 도구 코드 안에서 지킬 것.

다만 **개발할 때의 도구와 실행할 때의 두뇌는 구분**한다.

| 단계 | 사용 | 다루는 데이터 |
|---|---|---|
| 설계·정리 | claude.ai | 개념, 설계안, 집계 결과 |
| 개발·디버깅 | Claude Code + OMC + trajectory 플러그인 | 코드, 공개 데이터셋(Leipzig 등) |
| 실제 환자 데이터 실행 | 로컬 LLM(Ollama) + 파이썬 도구 | 환자 원본 신호 |

실행할 때의 두뇌까지 API 모델로 하면, 도구가 돌려준 결과가 대화에 들어가 외부로 나간다. "로컬이 핵심"이라는 출발점과 맞지 않는다.

### 그리고 싶은 구조

```
ECG 분석 에이전트
├─ 로컬 구역 (환자 원본 데이터가 머무는 곳)
│   ├─ 로컬 LLM (Ollama): "전처리 먼저 하자" → "R-peak 검출해" → 결과 해석
│   └─ 도구 (파이썬 함수)
│       ├─ wfdb로 파일 읽기
│       ├─ 필터링, R-peak 검출 (neurokit2)
│       ├─ 특징 추출
│       └─ TabPFN 예측
│
└─ API 구역 (원본은 절대 들어오지 않는 곳)
    ├─ API 모델 (Claude 등): 보고서 작성, 코드 리뷰, 실험 설계 조언
    └─ 받을 수 있는 것: 집계 지표, 비식별 요약만
```

### 스터디에서 배운 것이 어디에 쓰이나

| 배운 것 | 이 구조에서의 의미 |
|---|---|
| **2주차**: 반복과 종료는 모델이 아니라 코드가 제어해야 한다 | 전처리 → R-peak → 특징 → 예측 순서는 **고정된 파이프라인**으로 두고, LLM은 결과 해석과 이상 상황 판단에 쓴다. 의료 데이터에서 순서를 모델이 바꾸게 두면 재현성이 깨진다 |
| **2주차**: 검사하는 쪽은 일하는 쪽과 다른 환경에 둬야 한다 | 예측 결과 검증(환자 단위 분할 누수, 신호 품질)은 별도 그룹에서 |
| **3주차**: 그룹으로 묶으면 한 줄로 켜고 끌 수 있다 | 로컬 도구 묶음, API 도구 묶음을 각각 그룹으로. 보안 환경에서는 API 그룹을 통째로 끈다 |
| **4주차**: isolate로 그룹마다 다른 셸·정책을 줄 수 있다 | 로컬 그룹은 데이터 폴더 읽기 전용 셸, API 그룹은 데이터 폴더에 접근할 수 없는 셸 |
| **3·4주차**: 플러그인 코드(`node:fs`)는 isolate도 Sandbox도 안 막는다 | **데이터 경계는 isolate만으로 지켜지지 않는다.** 도구 코드 안에서 직접 막아야 한다 |

### 가장 중요하게 지킬 규칙

4주차까지 실험하면서 가장 크게 배운 건 이거다.

> **도구가 돌려준 결과는 모델의 대화 안으로 들어간다.**

API 모델이 호출한 도구가 원본 신호나 환자 정보를 결과로 돌려주면, 그 내용이 그대로 외부로 나간다. 셸을 아무리 잘 격리해도 이 길은 막히지 않는다. 그래서:

1. 원본 신호, 레코드 ID, 환자 정보를 돌려주는 도구는 **로컬 모델에게만** 연결한다.
2. API 쪽에 연결하는 도구는 **집계 결과만** 돌려주도록 도구 코드 안에서 강제한다 (예: "train VT 20, SVT 25" 같은 개수, 성능 지표).
3. 그 경계를 지키는지 확인하는 검사를 따로 둔다 (2주차의 교훈).

### 확인해야 할 것

아직 직접 확인하지 못한 부분이다.

- 로컬 에이전트의 실행 구조: Ollama를 두뇌로 쓰는 파이썬 에이전트를 직접 짤지, 도구를 MCP 서버로 만들어 여러 클라이언트에서 같이 쓸지
- 개발용(Claude)과 실행용(Ollama)이 **같은 도구 코드**를 공유하면서도, 실행용에서만 원본 데이터에 접근하도록 나누는 방법
- trajectory 플러그인이 기록하는 내용에 환자 정보가 섞이지 않게 하는 방법 (기록도 결국 데이터가 남는 곳이다)
- TabPFN을 로컬에서 실행할 때의 GPU 메모리 (RTX 5070 Ti, 12GB)
- 로컬 LLM이 도구 호출 순서와 결과 해석을 얼마나 안정적으로 하는지 (작은 모델일수록 2주차의 보고 양식 문제가 더 자주 생길 수 있다)

---

## 제출 파일

```
workspace/week4/hjchoidata/
├── README.md
├── plugins/
│   └── shell-probe.js
└── config/
    ├── preset.yml
    ├── agent.cordis.week4.yml
    └── smoke-test.mjs
```
