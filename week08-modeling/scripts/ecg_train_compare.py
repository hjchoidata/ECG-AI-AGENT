"""
모델 공정 비교 (8주차)

같은 특징, 같은 환자 단위 5-fold, 같은 기본 설정으로 여러 모델을 비교한다.

모델
  TabPFN (기본 v2)  /  XGBoost  /  LightGBM  /  CatBoost  /  로지스틱 회귀
  + "나이만" 모델: 성인 여부 하나만 쓰는 지름길 기준선
    (SVT는 전부 소아, VT는 거의 전부 성인이라 이것만으로 얼마나 맞히는지 잰다)

평가
  - 5-fold 의 시험 예측(out-of-fold)을 모아서 한 번에 채점 (모든 환자가 한 번씩 시험에 나옴)
  - 전체 Macro F1, Balanced Accuracy, 클래스별 재현율
  - 그룹 안 평가: 성인 안에서 VT/정상, 소아 안에서 SVT/정상
  - 소아 VT 조각을 각 모델이 뭐라고 맞혔는지

일부러 하지 않은 것
  - 하이퍼파라미터 튜닝 (한 모델만 튜닝하면 공정하지 않음)
  - 나이, 레코드 이름을 특징으로 넣기

사용법 (Ollama 가 GPU 를 쓰고 있으면 먼저: ollama stop qwen3:8b)
    python ecg_train_compare.py
    python ecg_train_compare.py --tabpfn-version v2.5   # 다른 TabPFN 버전 (로그인/라이선스 필요할 수 있음)
결과
    화면: 표 (집계만)
    work/oof_predictions.csv: 조각별 예측 (로컬 전용)
"""
import argparse
import csv
import os
import sys
import time
import warnings

import numpy as np

warnings.filterwarnings("ignore")

LABELS = ["NON_TACHY", "SVT", "VT"]
FEATURES = [
    "hr_median", "rr_mad_ratio", "n_peaks", "gap_ratio", "acf_hr", "acf_clarity",
    "qrs_width_ms", "amp_mv", "skew", "p_low", "p_mid", "p_high",
    "v1_amp_mv", "v1_skew", "v1_qrs_width_ms",
]
N_FOLDS = 5
SEED = 42


def load(path):
    with open(path, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    X = np.array([[float(r[k]) if r[k] not in ("", "nan", "None") else np.nan for k in FEATURES]
                  for r in rows], dtype=float)
    y = np.array([LABELS.index(r["label"]) for r in rows])
    groups = np.array([r["record"] for r in rows])
    adult = np.array([1.0 if r["group"] == "adult" else 0.0 for r in rows])
    return rows, X, y, groups, adult


def make_models(tabpfn_version):
    """이름 -> (만드는 함수, 사용할 특징 종류). 설치 안 된 건 건너뛴다."""
    models = {}
    try:
        os.environ.setdefault("TABPFN_MODEL_VERSION", tabpfn_version)
        import torch
        from tabpfn import TabPFNClassifier
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        models[f"TabPFN({tabpfn_version})"] = (lambda: TabPFNClassifier(device=dev, random_state=SEED), "feat")
    except Exception as e:
        print(f"[건너뜀] TabPFN: {type(e).__name__}: {e}")
    try:
        from xgboost import XGBClassifier
        models["XGBoost"] = (lambda: XGBClassifier(random_state=SEED, verbosity=0), "feat")
    except Exception as e:
        print(f"[건너뜀] XGBoost: {type(e).__name__}")
    try:
        from lightgbm import LGBMClassifier
        models["LightGBM"] = (lambda: LGBMClassifier(random_state=SEED, verbose=-1), "feat")
    except Exception as e:
        print(f"[건너뜀] LightGBM: {type(e).__name__}")
    try:
        from catboost import CatBoostClassifier
        models["CatBoost"] = (lambda: CatBoostClassifier(random_seed=SEED, verbose=0), "feat")
    except Exception as e:
        print(f"[건너뜀] CatBoost: {type(e).__name__}")
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    models["Logistic"] = (lambda: make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                                                LogisticRegression(max_iter=2000)), "feat")
    models["나이만(지름길)"] = (lambda: LogisticRegression(), "adult")
    return models


def fit_predict(make, Xtr, ytr, Xte):
    present = np.unique(ytr)
    m = make()
    if len(present) < len(LABELS):
        # 이 fold 학습 데이터에 없는 클래스가 있으면 라벨을 0..k-1 로 다시 매기고 되돌린다
        remap = {c: i for i, c in enumerate(present)}
        m.fit(Xtr, np.array([remap[c] for c in ytr]))
        pred = np.asarray(m.predict(Xte)).ravel().astype(int)
        return present[pred]
    m.fit(Xtr, ytr)
    return np.asarray(m.predict(Xte)).ravel().astype(int)


def scores(y, p, idx=None, labels=(0, 1, 2)):
    from sklearn.metrics import balanced_accuracy_score, f1_score, recall_score
    if idx is not None:
        y, p = y[idx], p[idx]
    labels = [l for l in labels if np.any(y == l)]
    return (f1_score(y, p, labels=labels, average="macro", zero_division=0),
            balanced_accuracy_score(y, p) if len(labels) > 1 else np.nan,
            recall_score(y, p, labels=labels, average=None, zero_division=0), labels)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default=os.path.join("work", "features.csv"))
    ap.add_argument("--tabpfn-version", default="v2")
    args = ap.parse_args()

    from sklearn.metrics import confusion_matrix
    from sklearn.model_selection import StratifiedGroupKFold

    rows, X, y, groups, adult = load(args.features)
    print(f"조각 {len(y)}개, 환자 {len(set(groups))}명, 클래스별 {dict(zip(LABELS, np.bincount(y, minlength=3)))}")
    folds = list(StratifiedGroupKFold(n_splits=N_FOLDS, shuffle=True, random_state=SEED).split(X, y, groups))
    for k, (tr, te) in enumerate(folds, 1):
        c = np.bincount(y[te], minlength=3)
        print(f"  fold {k}: 시험 환자 {len(set(groups[te]))}명, 정상 {c[0]} / SVT {c[1]} / VT {c[2]}")
        assert not (set(groups[tr]) & set(groups[te])), "환자 누수!"

    models = make_models(args.tabpfn_version)
    oof = {}
    for name, (make, kind) in models.items():
        feats = X if kind == "feat" else adult.reshape(-1, 1)
        pred = np.full(len(y), -1)
        t0 = time.time()
        try:
            for tr, te in folds:
                pred[te] = fit_predict(make, feats[tr], y[tr], feats[te])
        except Exception as e:
            print(f"[실패] {name}: {type(e).__name__}: {str(e)[:200]}")
            continue
        oof[name] = pred
        print(f"  {name} 완료 ({time.time() - t0:.0f}초)")

    is_adult = adult == 1
    print("\n=== 전체 (5-fold 시험 예측 합산) ===")
    print(f"{'모델':16s} {'Macro F1':>9s} {'Bal.Acc':>8s} {'정상 재현':>9s} {'SVT 재현':>9s} {'VT 재현':>8s}")
    for name, p in oof.items():
        f1, ba, rec, _ = scores(y, p)
        print(f"{name:16s} {f1:9.3f} {ba:8.3f} {rec[0]:9.3f} {rec[1]:9.3f} {rec[2]:8.3f}")

    print("\n=== 그룹 안에서 (지름길로는 못 푸는 문제) ===")
    print(f"{'모델':16s} {'성인: VT/정상 F1':>16s} {'소아: SVT/정상 F1':>17s}")
    for name, p in oof.items():
        fa, _, _, _ = scores(y, p, np.where(is_adult & (y != 1))[0], labels=(0, 2))
        fc, _, _, _ = scores(y, p, np.where(~is_adult & (y != 2))[0], labels=(0, 1))
        print(f"{name:16s} {fa:16.3f} {fc:17.3f}")

    child_vt = np.where((~is_adult) & (y == 2))[0]
    print(f"\n=== 소아 VT 조각 {len(child_vt)}개를 뭐라고 맞혔나 ===")
    for name, p in oof.items():
        print(f"  {name:16s} " + ", ".join(LABELS[i] for i in p[child_vt]))

    best = max(oof, key=lambda n: scores(y, oof[n])[0]) if oof else None
    if best:
        print(f"\n=== 혼동행렬: {best} (행=정답, 열=예측, 순서 {LABELS}) ===")
        print(confusion_matrix(y, oof[best], labels=[0, 1, 2]))

    out = os.path.join("work", "oof_predictions.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["record", "group", "label"] + list(oof))
        for i, r in enumerate(rows):
            w.writerow([r["record"], r["group"], r["label"]] + [LABELS[oof[n][i]] for n in oof])
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
