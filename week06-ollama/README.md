# Week 6 · 로컬 LLM(Ollama) 연결과 첫 심전도 분석

- 작성자: 최희진 (@hjchoidata)
- 글: [blog.md](blog.md) · 발표 대본: [presentation.md](presentation.md)

## 한 일

1. Ollama 설치, `qwen3:8b`와 `nemotron-3-nano:4b` 내려받기
2. DSH에 Ollama를 custom provider로 연결 (`http://localhost:11434/v1`, `openai-completions`)
3. 레코드 하나를 분석하는 스크립트 [`ecg_quick.py`](ecg_quick.py)를 로컬 qwen이 셸로 실행

## 결과

| 항목 | 내용 |
|---|---|
| 그래픽 메모리 (qwen3:8b, 컨텍스트 32K) | 9.8GB → KV 캐시 압축(q8_0)으로 **7.6GB** |
| qwen vs 네모트론 | 네모트론이 약 2배 빠름(133 vs 65 tok/s). 대신 도구를 고른 이유를 기록하지 않음 |
| 도구 수와 토큰 | 기본 모드 "안녕" 한마디에 7.4K, 셸 하나뿐인 Minimal 모드는 3턴에 7.6K |
| 첫 분석 | 평균 심박수 169.7bpm. 샌드박스를 켠 상태에서 로컬 모델이 실행 |

## 발견

- **`:cloud`가 붙은 Ollama 모델은 로컬이 아니다.** 이름만 Ollama이고 데이터는 Ollama 서버로 간다.
- **파이썬이 크래시했는데 qwen은 "분석이 완료되었습니다"라고 보고했다.** 2주차의 "작업자의 완료를 믿지 말라"가 로컬 모델에서도 그대로 나왔다.
- 크래시 원인은 샌드박스가 아니라 **conda 환경의 PATH**였다. 조건을 하나씩 빼보며 범인을 찾았다.
- qwen이 숫자는 맞게 옮겼지만 해석을 틀렸다("변동성이 높다" ← 실제로는 낮음). → 해석은 코드가 기준표로 붙이기로 함 (7주차)
