# ECG-AI-AGENT

**환자 데이터는 내 컴퓨터 밖으로 나가지 않는 심전도 분석 Agent**

가짜연구소(Pseudo-Lab) 스터디 **All About Harness**에서 DeepSeek Harness(DSH)로 에이전트 구조를 배우고, 그 위에 **로컬 LLM + 심전도 분석 도구**로 나만의 Agent를 만든 기록입니다. 2주차부터 12주차까지 실험, 코드, 블로그 글, 발표 대본을 남겼습니다.

- 작성자: 최희진 ([@hjchoidata](https://github.com/hjchoidata))
- 데이터: [Leipzig Heart Center ECG-Database](https://physionet.org/content/leipzig-heart-center-ecg) (PhysioNet 공개 데이터, 소아 29명 + 성인 10명). 데이터는 이 레포에 포함하지 않습니다.

> ⚠️ 이 프로젝트의 분류 결과는 리듬 종류를 나눈 것이며, 임상 진단이나 응급도 판단이 아닙니다. 의료기기가 아닙니다.

---

## 왜 만들었나

스터디 오프라인 모임에서 헬스케어·보험 쪽 분들과 이야기를 나눴습니다. 민감한 데이터를 다루는 곳은 보안 때문에 외부 LLM API를 부를 수 없어서, 예전엔 밖에서 짠 코드를 사내 환경에 손으로 다시 입력했다고 합니다. 로컬 LLM 덕분에 나아졌지만 결론은 "그래도 여전히 로컬이 중요하다"였습니다.

그래서 목표를 이렇게 잡았습니다.

> **원본 심전도와 개인 단위 결과는 로컬 LLM과 로컬 도구만 다루고, 외부 API에는 집계 결과만 보낸다.**

## 한눈에 보는 12주

| 주차 | 주제 | 핵심 발견 |
|---|---|---|
| 1 | 스터디 시작 | 자기소개 |
| [2](week02-ralph-verified) | 반복 실행 플러그인 `ralph_verified` | 작업자의 "완료"를 믿지 않고 매번 고정 테스트로 검증. 그런데 **검사 담당이 작업자와 같은 샌드박스에 갇혀** 검증이 무너짐 |
| [3](week03-plugin-group) | 플러그인 그룹화 + ECG 도구 | 플러그인 코드가 `node:fs`로 읽으면 **샌드박스가 막지 않음** |
| [4](week04-isolate-sandbox) | isolate로 그룹별 셸 환경 | 그룹마다 다른 권한을 줄 수 있음. 단, **윈도우 샌드박스는 쓰기만 막고 읽기는 못 막음** |
| [5](week05-local-first-design) | 로컬 우선 ECG Agent 설계 | 데이터를 L0(원본)~L3(코드)로 등급화. **API 모델이 부를 수 있는 도구가 곧 데이터가 나가는 길** |
| [6](week06-ollama) | Ollama 연결, 첫 분석 | 로컬 qwen이 **크래시를 "완료"라고 보고**. 원인은 모델도 하네스도 아닌 실행 환경(PATH) |
| [7](week07-ecg-pipeline) | 분석 파이프라인 + DSH 플러그인 | 라이브러리 기본값이 **200bpm 넘는 심장을 못 셈**. 성인 VT에서 검출기가 박동을 덩어리째 놓침 → 도구가 **스스로 "측정 불가"**를 말하게 함 |
| [8](week08-modeling) | 분류 모델 공정 비교 | **VT 라벨의 4분의 3이 가짜**였음. 바로잡고 같은 조건에서 비교하니 1등과 2등의 차이가 통계적으로 불분명 → **두 모델이 다르면 의료진에게 넘기는 구조** |
| [9](week09-detection-exit-filter) | 사건 탐지 + 출구 필터 + 누출 시험 | 분류기를 탐지기로 바꿔 임상 표준(EC57)으로 평가. 2차 의견으로 **거짓 경보 절반**. 외부 모델 누출 시험 5문항 모두 차단. **"거절"이 아니라 "도구가 없어서 불가능"**임을 설정과 호출 기록으로 확인 |
| [10](week10-rule-c-n8n) | 3모델 다수결 + 통합 시연 + n8n | 계열이 다른 모델을 더한 다수결로 **검토 요청 절반 이하**, VT는 더 찾음. 작은 로컬 모델이 가린 값을 숫자로 바꿔 말하고 금지된 요청을 따르려 해도 **출구 파일은 코드가 써서 그대로**. n8n 재검사를 다른 언어로 만들어 출구 필터의 빈틈을 찾음 |
| [12](week12-alarm-merge) | 경보 합치기 + 재평가 | 겹치는 창 때문에 한 사건을 여러 번 세던 문제를 고치고 전부 다시 평가. 규칙의 순위는 그대로, 2차 의견의 정밀도는 **0.818 → 0.803으로 내려감**(맞은 경보를 중복으로 셌음). 최종 수치는 이 폴더 |

## 핵심 발견 일곱 가지

1. **샌드박스는 생각보다 좁게 막는다.** 셸의 쓰기만 막고, 읽기와 플러그인 코드의 직접 접근은 막지 않는다. 그래서 경계는 샌드박스가 아니라 **도구 코드 안에서** 지킨다. (3·4주차)
2. **도구가 돌려준 결과는 모델 대화에 들어간다.** 그래서 외부 API 모델에 연결하는 도구는 집계 결과만 돌려주게 설계했다. 오류 메시지 속 파일 경로도 새는 길이었다. (5·7주차)
3. **모델의 말, 라이브러리 기본값, 내 검사 코드 모두 조용히 틀렸다.** 에러도 경고도 없이 그럴듯한 숫자가 나왔다. 그래서 정답(전문가 주석)과 맞춰보고, 맞춰볼 수 없을 때는 도구가 "모르겠다"고 말하게 했다. (6·7주차)
4. **작은 데이터에서는 모델 선택보다 데이터 품질이, 튜닝보다 기본값이 나았다.** 라벨을 가이드라인 근거로 바로잡자 모든 모델의 점수가 크게 올랐고, 하이퍼파라미터 튜닝은 오히려 VT를 더 놓치게 만들었다. (8주차)
5. **1등을 고르기보다, 모델들이 의견이 갈리는 곳을 사람에게 넘겼다.** 39명 중 6명만 "검토 필요"로 표시하고, 검토 없이 지나간 VT는 0건이었다. (8주차)
6. **모델이 거절한 것과 모델이 할 수 없는 것은 다르다.** 외부 모델의 거절은 판단일 뿐이라, 경계는 **붙이는 도구(설정)로** 정하고 확인도 모델의 자기소개가 아니라 **실제 호출 기록**으로 했다. (9주차)
7. **숫자를 문장으로 옮기는 일은 모델보다 코드가 정확하다.** 로컬 모델은 "경보 1건"을 "모델 1개"로, 가린 값 `<5`를 27로 옮겼다. 도구 출력을 "숫자 하나에 뜻 하나"로 바꾸자 고쳐졌고, 밖으로 나가는 파일은 처음부터 코드가 썼기 때문에 영향이 없었다. (10주차)

## 지금 구조

```
┌──────────────────── 로컬 (내 노트북) ────────────────────┐
│                                                          │
│  [로컬 LLM: Ollama qwen3:8b]                              │
│        │  도구 호출: 레코드 이름만 넘김                    │
│        ▼                                                 │
│  [DSH 플러그인 ecg-tools.js]  ← 실행 경로·설정은 코드에 고정 │
│        ▼                                                 │
│  [파이프라인] 읽기 → 품질 → 필터 → R-peak → 정답 비교 → 특징 │
│        │  R-peak 위치 등 개인 단위 결과는 파일로만 저장      │
│        │  검출이 무너지면 심박수를 내지 않고 "측정 불가"     │
│        ▼                                                 │
│  [분류] LightGBM + TabPFN 2차 의견                        │
│        │  둘이 다르면 "의료진 검토 필요"                   │
│        ▼                                                 │
│  [탐지] 기록 전체를 2초씩 밀며 VT/SVT 사건 찾기 (9주차)     │
│        │  사건 시각은 로컬 모델에게만                      │
│        ▼                                                 │
│  [출구 필터] 집계만 통과, 1~4는 "<5", 여집합은 "hidden"    │
│             ID·경로·시각 보이면 아무것도 안 쓰고 멈춤        │
└────────┼─────────────────────────────────────────────────┘
         ▼ export/summary.json 하나만
   ├─ [외부 API 모델] 도구는 read_export_summary 하나, 셸 없음
   └─ [n8n] 127.0.0.1 전용, export 폴더만, JS로 한 번 더 검사 → 로컬 Ollama 보고서
```

## 8주차 모델 비교 결과

같은 특징 15개, 같은 **환자 단위 5-fold 교차 검증**, 모든 모델 기본 설정으로 비교했습니다. (1,001조각, 환자 39명, VT 32조각)

| 모델 | Macro F1 | VT 재현율 |
|---|---|---|
| LightGBM | **0.961** | 0.969 |
| CatBoost | 0.913 | 0.750 |
| XGBoost | 0.902 | 0.688 |
| 로지스틱 회귀 | 0.867 | 0.875 |
| TabPFN (v2) | 0.815 | 0.969 |
| 나이만 보는 모델 (지름길 확인용) | 0.428 | 0.000 |

- LightGBM과 TabPFN의 차이는 환자 단위 부트스트랩 95% 구간 **[−0.257, +0.019]**로 0을 포함 → 통계적으로 분명하지 않음
- TabPFN 오답 50개 중 40개가 **한 환자**에게서 나옴 (학습 데이터에 없던 모양)
- **2차 의견 구조**: LightGBM 결과를 쓰고 TabPFN과 다르면 검토 표시 → 환자 6명 표시, 검토 없이 지나간 VT 0건

자세한 과정은 [8주차 글](week08-modeling/blog.md)에 있습니다.

## 기술 스택

| 영역 | 사용한 것 |
|---|---|
| 에이전트 하네스 | DeepSeek Harness (DSH): Plugin, Service, Preset, cordis:group, isolate |
| 로컬 LLM | Ollama (qwen3:8b, nemotron-3-nano:4b), KV 캐시 압축 |
| 심전도 처리 | Python, wfdb, NeuroKit2, SciPy |
| 모델링 | TabPFN, LightGBM, XGBoost, CatBoost, scikit-learn, Optuna |
| 플러그인 | JavaScript (Node.js) |
| 개발 환경 | Windows + WSL2, conda, RTX 5070 Ti Laptop (12GB) |

## 폴더 구조

```
ECG-AI-AGENT/
├── week02-ralph-verified/     README, 플러그인 코드
├── week03-plugin-group/       README, ECG 도구 플러그인 2개, 설정
├── week04-isolate-sandbox/    README, 발표 대본, shell-probe 플러그인, 설정
├── week05-local-first-design/ README(설계서), 블로그, 발표 대본
├── week06-ollama/             README, 블로그, 발표 대본, 첫 분석 스크립트
├── week07-ecg-pipeline/       README, 블로그, 발표 대본, 부록, 파이프라인·플러그인 코드
├── week08-modeling/           README, 블로그, 발표 대본, 세그먼트·특징·모델 비교 코드
├── week09-detection-exit-filter/ README, 블로그, 발표 대본, 탐지·평가·출구 필터 코드, DSH 플러그인과 Report preset
├── week10-rule-c-n8n/         README, 블로그, 발표 대본, 3모델 다수결·출구 필터·DSH·n8n 설정
└── week12-alarm-merge/        README, 블로그, 발표 대본, 경보 합치기를 넣은 탐지·평가 코드 (최종 수치)
```

## 실행해보려면

1. PhysioNet에서 Leipzig Heart Center ECG-Database를 받아 `ecg-lab/data/`에 `.hea`, `.dat`, `.atr`과 `*-subject-info.csv`를 넣습니다.
2. `week07-ecg-pipeline/scripts/`와 `week08-modeling/scripts/`의 `.py` 파일을 `ecg-lab/`에 같이 둡니다.
3. conda 환경에서:
   ```
   pip install wfdb neurokit2 scipy numpy scikit-learn
   pip install tabpfn lightgbm xgboost catboost optuna   # 8주차 모델링
   python ecg_pipeline.py all --record x0014
   python ecg_make_segments.py
   python ecg_features.py
   python ecg_train_compare.py
   ```
4. DSH 연결은 [7주차 README](week07-ecg-pipeline)를 참고하세요.

코드 속 `C:\Users\<you>\...`, `C:\path\to\...`는 각자 환경에 맞게 바꿔야 합니다.

## 다음 계획

- **합성 심전도로 "새 데이터" 시연**: 검증된 생성기(ECGSYN)로 만든 기록을 넣어 파이프라인과 경보가 어떻게 움직이는지 보여 주기. 성능 수치로는 쓰지 않음
- 로컬 검토 화면(Streamlit, 127.0.0.1)
- 다른 공개 데이터로 외부 검증

## 라이선스

코드와 글은 [MIT License](LICENSE)를 따릅니다. 심전도 데이터는 포함하지 않으며, 데이터 이용 조건은 [PhysioNet 데이터 페이지](https://physionet.org/content/leipzig-heart-center-ecg)를 따릅니다.
