# Week 8 · 분류 모델 공정 비교와 2차 의견 구조

- 작성자: 최희진 (@hjchoidata)
- 글: [blog.md](blog.md) · 발표 대본: [presentation.md](presentation.md)

10초 심전도 조각을 **정상 / SVT / VT**로 분류했습니다.

## 실행 순서

`scripts/`의 파일을 `ecg-lab/`에 두고 (7주차 `ecg_pipeline.py`도 같은 폴더에 필요해서 사본을 넣어두었습니다):

```
python ecg_hr_compare.py         # 자기상관 심박수 vs R-peak 심박수 (정답 대비)
python ecg_rhythm_inventory.py   # 정답지에 어떤 리듬이 얼마나 있나
python ecg_make_segments.py      # 10초 조각 + 라벨 (3주차 검사 규칙으로 자체 점검)
python ecg_features.py           # 조각별 특징 15개
python ecg_train_compare.py      # 모델 6개 공정 비교 (환자 단위 5-fold)
python ecg_tune.py               # 중첩 교차 검증 튜닝 + 부트스트랩 신뢰구간
python ecg_ensemble_check.py     # 앙상블 규칙 비교 (2차 의견)
```

## 라벨 근거

| 리듬 | 라벨 | 근거 |
|---|---|---|
| N | NON_TACHY | |
| AVRT, AVNRT, AFL, EAT | SVT | 2019 ESC SVT 가이드라인의 SVT 정의 |
| VT | VT | |
| AFIB | 제외 | ESC 2019, ACC/AHA/HRS 2015 모두 SVT에서 제외 |
| 카테터 자극 리듬 | 제외 | 의사가 만든 리듬 |

## 결과

| 질문 | 답 |
|---|---|
| 라벨은 맞았나? | 처음엔 **VT 라벨의 4분의 3이 가짜**. 박동 단위로 다시 확인해 131 → 32조각 |
| 모델이 나이를 배웠나? | 아니다. 나이만 모델 Macro F1 0.43, 실제 모델 0.82~0.96. 같은 나이대 안에서도 0.9 이상 |
| 최고 모델은? | LightGBM 0.961. TabPFN 0.815와의 차이는 95% 구간 [−0.257, +0.019]로 **불분명** |
| 튜닝 효과는? | TabPFN 변화 없음, LightGBM은 **나빠짐** (놓친 VT 1 → 5개) |
| 최종 구조는? | LightGBM + TabPFN **2차 의견**. 환자 6명 검토 표시, 검토 없이 지나간 VT 0건 |

## 한계

- 글에 나오는 예전 프로젝트 점수(0.65, 0.81)와 직접 비교할 수 없음. 개인 확장 때의 세 클래스는 normal/ntach/tach로 달랐고, 팀 프로젝트의 조건도 같은지 확인되지 않음 (2026-12-30 덧붙임)
- 애매한 조각을 뺀 깨끗한 조각으로 본 시험이라, 긴 기록에서 사건을 찾는 성능과는 다름 ([12주차](../week12-alarm-merge): VT 49/99)
- 환자 39명, VT 32조각. 순위와 수치는 크게 흔들릴 수 있음
- 주 모델(LightGBM) 선택은 비교 결과를 본 다음에 했음. 새 데이터로 다시 확인 필요
- QRS 폭은 거친 추정값
