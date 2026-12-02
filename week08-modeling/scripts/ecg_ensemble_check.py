"""
앙상블 규칙 비교 (8주차)

ecg_train_compare.py 가 저장한 5-fold 시험 예측(work/oof_predictions.csv)으로 계산한다.
새로 학습하지 않는다. 규칙은 결과를 보기 전에 정했고, 조정할 기준값이 없다.

규칙
  A. 다수결        : LightGBM, TabPFN, CatBoost 투표 (셋 다 다르면 LightGBM)
  B. VT 안전망     : LightGBM 결과, 단 TabPFN 이 VT 라고 하면 VT
  C. 2차 의견      : LightGBM 결과를 그대로 쓰고, TabPFN 과 다르면 "검토 필요" 표시
                     → 성능은 LightGBM 과 같고, 대신 "틀린 것 중 몇 개가 검토 표시 안에 들어갔나"를 본다

사용법:
    python ecg_ensemble_check.py
"""
import csv
import os
import sys
from collections import Counter

import numpy as np

LABELS = ["NON_TACHY", "SVT", "VT"]
SEED = 42
N_BOOT = 1000


def macro_f1(y, p):
    from sklearn.metrics import f1_score
    labs = [l for l in LABELS if l in set(y)]
    return f1_score(y, p, labels=labs, average="macro", zero_division=0)


def boot(y, p, g):
    rng = np.random.default_rng(SEED)
    pats = np.unique(g)
    idx_by = {q: np.where(g == q)[0] for q in pats}
    v = []
    for _ in range(N_BOOT):
        idx = np.concatenate([idx_by[q] for q in rng.choice(pats, len(pats), replace=True)])
        v.append(macro_f1(y[idx], p[idx]))
    return np.percentile(v, [2.5, 97.5])


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    path = os.path.join("work", "oof_predictions.csv")
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    tab = next(k for k in rows[0] if k.startswith("TabPFN"))
    y = np.array([r["label"] for r in rows])
    g = np.array([r["record"] for r in rows])
    lgb = np.array([r["LightGBM"] for r in rows])
    tpf = np.array([r[tab] for r in rows])
    cat = np.array([r["CatBoost"] for r in rows])

    vote = []
    for a, b, c in zip(lgb, tpf, cat):
        cnt = Counter([a, b, c]).most_common()
        vote.append(cnt[0][0] if cnt[0][1] >= 2 else a)
    vote = np.array(vote)
    safety = np.where(tpf == "VT", "VT", lgb)

    print(f"조각 {len(y)}개, 환자 {len(set(g))}명, VT {np.sum(y == 'VT')}개\n")
    print(f"{'규칙':22s} {'Macro F1':>9s} {'95% 구간':>15s} {'놓친 VT':>8s} {'잘못 부른 VT':>12s}")
    for name, p in [("LightGBM 단독", lgb), (f"{tab} 단독", tpf), ("A. 다수결", vote), ("B. VT 안전망", safety)]:
        lo, hi = boot(y, p, g)
        miss = int(np.sum((y == "VT") & (p != "VT")))
        false_vt = int(np.sum((y != "VT") & (p == "VT")))
        print(f"{name:22s} {macro_f1(y, p):9.3f}  [{lo:.3f}, {hi:.3f}] {miss:8d} {false_vt:12d}")

    flag = lgb != tpf
    wrong = lgb != y
    print("\n=== C. 2차 의견 (LightGBM 결과 + 두 모델이 다르면 '검토 필요') ===")
    print(f"  검토 표시: 조각 {flag.sum()}개 ({flag.mean():.1%}), 환자 {len(set(g[flag]))}명")
    print(f"  LightGBM 이 틀린 조각 {wrong.sum()}개 중 검토 표시 안에 들어간 것: {np.sum(wrong & flag)}개")
    vt_missed = (y == "VT") & (lgb != "VT")
    print(f"  LightGBM 이 놓친 VT {vt_missed.sum()}개 중 검토 표시된 것: {np.sum(vt_missed & flag)}개")
    print(f"  검토 표시 없이 그냥 틀린 조각: {np.sum(wrong & ~flag)}개")
    print("\n  검토 표시가 몰린 환자 (조각 수):")
    for rec, n in Counter(g[flag]).most_common(8):
        print(f"    {rec}: {n}")


if __name__ == "__main__":
    main()
