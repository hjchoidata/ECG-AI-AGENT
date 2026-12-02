## 부록: Minimal mode에서 무엇을 바꿔 ECG Local preset을 만들었나

DSH에서 Preset은 "이 에이전트에게 어떤 프롬프트와 어떤 도구를 줄까"를 적어둔 **폴더**다. 새로 짜지 않고, 기본으로 들어 있는 **Minimal mode**(셸 도구 하나뿐인 가장 단순한 모드)를 폴더째 복사해서 시작했다.

### 폴더에서 바뀐 것

```
C:\Users\<you>\.dsh\.agent-presets\ecg-minimal\
├── preset.yml          ✏️ 이름과 설명만 변경
├── agent.cordis.yml    ✏️ 두 군데 변경 (아래)
└── plugins\            ➕ 새 폴더
    └── ecg-tools.js    ➕ 이번 주에 만든 플러그인
```

`preset.yml`은 화면에 보이는 이름만 바꿨다.

```yaml
name: ECG Local
description: Minimal 복사본 + ecg-tools (로컬 ECG 분석)
```

### agent.cordis.yml에서 바뀐 것

이 파일은 에이전트를 이루는 부품들의 **목록**이다. 왼쪽 끝에서 시작하는 `- id:` 하나가 부품 하나다. Minimal 원본에는 부품이 두 개 있다.

1. `persona`: 시스템 프롬프트
2. `persistent-shell`: PowerShell 셸 도구

여기서 1번의 내용을 바꾸고, 맨 아래에 3번을 붙였다. diff로 보면 이게 전부다. (`-`는 지운 줄, `+`는 추가한 줄, `...`는 원본 그대로라 생략한 부분)

```diff
 # The `minimal` agent preset: a fixed-prompt, single-tool coding-agent composition.
 # ...

 # 부품 1: 시스템 프롬프트
 - id: persona
   name: '@deepseek-ai/dsh-persona'
   config:
-    prefix: You are a helpful software engineer assistant.
+    prefix: |-
+      You analyze ECG records on this computer.
+      Use ecg_list_records to see records and ecg_analyze to analyze one. Use step "all" unless asked otherwise.
+      If a tool result starts with ERROR, the analysis failed: say it failed and give the reason. Never say it is complete.
+      Use the labels exactly as the tool gives them. Do not re-interpret the numbers yourself.
+      Answer in Korean.
     complete: true
     includeRuntimeContext: false

 # 부품 2: PowerShell 셸 도구 (원본 그대로)
 - id: persistent-shell
   name: cordis:group
   group: true
   isolate:
     terminals: true
   config:
     ...

+# 부품 3: 이번 주에 만든 플러그인
+- id: ecg-tools
+  name: ./plugins/ecg-tools.js
+  config:
+    python: 'C:\path\to\miniconda3\envs\ecg\python.exe'
+    labDir: 'C:\Users\<you>\ecg-lab'
+    seconds: 60
```

### 바꾼 이유

**부품 1, 시스템 프롬프트.** Minimal의 시스템 프롬프트는 원래 `You are a helpful software engineer assistant.` **한 줄이 전부**다. 바로 아래 `complete: true`는 "이게 프롬프트 전체이니 다른 안내문을 덧붙이지 말라"는 뜻이다. 그래서 여기 적는 몇 줄이 로컬 모델이 받는 지시의 거의 전부가 된다.

추가한 다섯 줄 중 두 줄은 지난주(6주차)에 qwen이 틀린 것을 막기 위한 것이다.

| 줄 | 막으려는 것 |
|---|---|
| `If a tool result starts with ERROR ... Never say it is complete.` | 스크립트가 죽었는데 "분석이 완료되었습니다"라고 한 것 |
| `Use the labels exactly as the tool gives them ...` | 숫자를 제멋대로 해석해서 "변동성이 높다"고 한 것 |

도구 결과에도 같은 경고가 붙으니, 프롬프트와 도구에서 **이중으로** 막는 셈이다.

**부품 3, 플러그인 등록.** `name`은 플러그인 파일 위치이고, `config`는 플러그인에 넘기는 설정이다. 파이썬 경로와 작업 폴더를 **모델이 아니라 이 설정 파일이** 정한다. 모델이 바꾸면 안 되는 값은 여기에 둔다.

**부품 2, 셸 도구는 그대로.** 일부러 남겨뒀다. "셸이 옆에 있어도 qwen이 전용 도구를 고르는지" 보고 싶었다. 결과적으로 qwen은 셸을 한 번도 쓰지 않았다. 하지만 셸이 있으면 모델이 데이터 파일을 직접 열어볼 수 있는 길이 남는다. 다음에는 빼는 게 맞다.

### 정리

| 파일 | 한 일 |
|---|---|
| `preset.yml` | 이름 변경 |
| `agent.cordis.yml` | 시스템 프롬프트 교체, 플러그인 한 줄 등록 |
| `plugins/ecg-tools.js` | 새로 추가 |

**파일 두 개를 조금 고치고 두 개를 새로 만든 것**이 Preset 만들기의 전부였다.

YAML이라 들여쓰기 한 칸만 틀려도 DSH가 이 Preset을 못 읽는다. `prefix:` 앞은 4칸, 그 아래 문장들은 6칸, 새 부품의 `- id:`는 0칸이다.
