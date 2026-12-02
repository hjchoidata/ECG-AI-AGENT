# Week 7 · 심전도 분석 파이프라인과 DSH 플러그인

- 작성자: 최희진 (@hjchoidata)
- 글: [blog.md](blog.md) · 발표 대본: [presentation.md](presentation.md) · 부록: [Minimal에서 무엇을 바꿔 Preset을 만들었나](appendix-preset.md)

## 구조

```
[qwen] "x0014 분석해줘"
   → ecg_analyze({ record: "x0014" })      ← 모델은 레코드 이름만 넘김
[dsh/ecg-tools.js]                          ← 파이썬 경로·PATH·스크립트는 설정에 고정
[scripts/ecg_pipeline.py]
   load → quality → filter → rpeak → rpeak_check → features
[qwen이 받는 것] 요약 숫자 + 코드가 붙인 한국어 라벨, 또는 "ERROR: ..." / "측정 불가"
```

## 파일

| 파일 | 역할 |
|---|---|
| `scripts/ecg_pipeline.py` | 단계별 분석. 항상 JSON 출력 (`ok`, `error`, `hint`) |
| `scripts/ecg_batch.py` | 전 레코드 R-peak 검출 방법 6가지 비교 |
| `scripts/ecg_lead_check.py` | 12유도별 R-peak 비교 |
| `scripts/ecg_diag.py` | "못 찾은 건가, 위치만 어긋난 건가" 진단 |
| `scripts/ecg_reliability_check.py` | R-peak 자기 점검이 나쁜 기록을 잡는지 정답으로 채점 |
| `dsh/ecg-tools.js` | DSH 플러그인. 도구 `ecg_list_records`, `ecg_analyze` |
| `dsh/ecg-local-block.yml` | ECG Local preset에 붙이는 설정 블록 |

## 발견

| 무엇이 틀렸나 | 어떻게 막았나 |
|---|---|
| 영어 라벨을 번역하다 "약간 **불규칙**"으로 미끄러짐 | 코드가 한국어 라벨을 직접 정함 |
| 오류 메시지에 **파일 전체 경로**가 담겨 대화에 들어감 | 예외 메시지 속 경로를 가림 |
| neurokit2 기본값 `mindelay=0.3`이 **200bpm 넘는 심장을 못 셈** (39명 중 21명이 200 초과) | 정답 주석으로 채점해 0.2초로 변경 (소아 민감도 0.919 → 0.987) |
| 데이터셋 고유 박동 기호 `X`를 몰라서 **내 검사 코드가 "정확도 낮음"으로 오판** | "박동 아닌 기호"만 빼는 방식으로 변경 |
| 성인 VT에서 검출기가 **박동을 몇 초씩 통째로 놓치고도** 심박수를 냄 | 빈 구간 자기 점검: 나쁜 기록 10개 중 7개 경고, 헛경보 0. 이때는 심박수를 내지 않음 |

## DSH 연결

1. DSH의 **Minimal mode** preset을 폴더째 복사 (`.dsh/.agent-presets/ecg-minimal/`)
2. `plugins/ecg-tools.js` 추가, `agent.cordis.yml` 맨 아래에 `dsh/ecg-local-block.yml` 내용 추가
3. 시스템 프롬프트(persona) 수정 → [부록](appendix-preset.md) 참고
4. DSH 재시작 후 새 세션에서 ECG Local + 로컬 모델 선택
