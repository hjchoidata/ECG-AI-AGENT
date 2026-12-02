"""
하이퍼파라미터 튜닝 (8주차) — 중첩 교차 검증 + 환자 단위 부트스트랩 신뢰구간

바깥 5-fold (채점용): ecg_train_compare.py 와 같은 환자 묶음
안쪽 3-fold (튜닝용): 바깥 학습 데이터 안에서만 다시 환자 단위로 나눠 Optuna 로 탐색
  → 시험 환자는 튜닝에 한 번도 쓰이지 않는다

모델별 탐색
  LightGBM / XGBoost / CatBoost : Optuna, 각각 --trials 번 (기본 20)
  TabPFN                         : 조절 가능한 값이 적어 격자 12조합
                                   (n_estimators 4/8/16 x softmax_temperature 0.6/0.9 x balance_probabilities)
  공통 목표: 안쪽 교차 검증 Macro F1 최대

결과
  - 기본 설정 vs 튜닝 후 Macro F1 / Bal.Acc / VT 재현·정밀
  - 환자 단위 부트스트랩 95% 신뢰구간 (1000번)
  - 1등 모델 대비 차이의 신뢰구간 (0을 포함하면 "차이가 있다고 말하기 어렵다")

사용법 (먼저 ollama stop qwen3:8b)
    python ecg_tune.py                       # 전부 (CatBoost 때문에 15~25분)
    python ecg_tune.py --models LightGBM TabPFN --trials 10   # 빠르게
"""
import argparse
import csv
import os
import sys
import time
import warnings

import numpy as np

warnings.filterwarnings("ignore")

# TabPFN 버전 고정: 지정 안 하면 기본값(3.5)을 쓰고, 3.5는 로그인·비상업 라이선스가 필요해서 브라우저가 열린다.
# ecg_train_compare.py 와 같은 v2 로 맞춘다. (다른 버전을 쓰려면 실행 전에 환경 변수로 지정)
os.environ.setdefault("TABPFN_MODEL_VERSION", "v2")

from ecg_train_compare import FEATURES, LABELS, N_FOLDS, SEED, load  # noqa: E402

INNER_FOLDS = 3
N_BOOT = 1000


# ---------------------------------------------------------------- 모델 만들기
def make_lgbm(p=None):
    from lightgbm import LGBMClassifier
    p = dict(p or {})
    if p:
        p["bagging_freq"] = 1
    return LGBMClassifier(random_state=SEED, verbose=-1, **p)


def make_xgb(p=None):
    from xgboost import XGBClassifier
    p = dict(p or {})
    p.pop("balanced", None)
    return XGBClassifier(random_state=SEED, verbosity=0, **p)


def make_cat(p=None):
    from catboost import CatBoostClassifier
    p = dict(p or {})
    if p.get("auto_class_weights") == "None":
        p.pop("auto_class_weights")
    return CatBoostClassifier(random_seed=SEED, verbose=0, **p)


def make_tabpfn(p=None):
    import torch
    from tabpfn import TabPFNClassifier
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    return TabPFNClassifier(device=dev, random_state=SEED, **(p or {}))


def space_lgbm(t):
    return {
        "num_leaves": t.suggest_int("num_leaves", 4, 64, log=True),
        "learning_rate": t.suggest_float("learning_rate", 1e-2, 0.3, log=True),
        "n_estimators": t.suggest_int("n_estimators", 50, 500, log=True),
        "min_child_samples": t.suggest_int("min_child_samples", 5, 50),
        "subsample": t.suggest_float("subsample", 0.5, 1.0),
        "colsample_bytree": t.suggest_float("colsample_bytree", 0.5, 1.0),
        "reg_lambda": t.suggest_float("reg_lambda", 1e-3, 10, log=True),
        "class_weight": t.suggest_categorical("class_weight", [None, "balanced"]),
    }


def space_xgb(t):
    return {
        "max_depth": t.suggest_int("max_depth", 2, 8),
        "learning_rate": t.suggest_float("learning_rate", 1e-2, 0.3, log=True),
        "n_estimators": t.suggest_int("n_estimators", 50, 500, log=True),
        "subsample": t.suggest_float("subsample", 0.5, 1.0),
        "colsample_bytree": t.suggest_float("colsample_bytree", 0.5, 1.0),
        "min_child_weight": t.suggest_float("min_child_weight", 1, 10, log=True),
        "reg_lambda": t.suggest_float("reg_lambda", 1e-3, 10, log=True),
        "balanced": t.suggest_categorical("balanced", [False, True]),
    }


def space_cat(t):
    return {
        "depth": t.suggest_int("depth", 3, 8),
        "learning_rate": t.suggest_float("learning_rate", 1e-2, 0.3, log=True),
        "iterations": t.suggest_int("iterations", 100, 800, log=True),
        "l2_leaf_reg": t.suggest_float("l2_leaf_reg", 1, 10, log=True),
        "auto_class_weights": t.suggest_categorical("auto_class_weights", ["None", "Balanced"]),
    }


TABPFN_GRID = [
    {"n_estimators": n, "softmax_temperature": s, "balance_probabilities": b}
    for n in (4, 8, 16) for s in (0.6, 0.9) for b in (False, True)
]

MODELS = {
    "LightGBM": (make_lgbm, space_lgbm),
    "XGBoost": (make_xgb, space_xgb),
    "CatBoost": (make_cat, space_cat),
    "TabPFN": (make_tabpfn, None),
}


# ---------------------------------------------------------------- 학습/예측
def fit_predict(make, params, Xtr, ytr, Xte):
    from sklearn.utils.class_weight import compute_sample_weight

    present = np.unique(ytr)
    remap = {c: i for i, c in enumerate(present)}
    yfit = np.array([remap[c] for c in ytr])
    m = make(params)
    kw = {}
    if params and params.get("balanced"):
        kw["sample_weight"] = compute_sample_weight("balanced", yfit)
    m.fit(Xtr, yfit, **kw)
    pred = np.asarray(m.predict(Xte)).ravel().astype(int)
    return present[pred]


def macro_f1(y, p):
    from sklearn.metrics import f1_score
    labs = [l for l in range(len(LABELS)) if np.any(y == l)]
    return f1_score(y, p, labels=labs, average="macro", zero_division=0)


def inner_score(make, params, X, y, g):
    from sklearn.model_selection import StratifiedGroupKFold
    pred = np.full(len(y), -1)
    for tr, te in StratifiedGroupKFold(n_splits=INNER_FOLDS, shuffle=True, random_state=SEED).split(X, y, g):
        pred[te] = fit_predict(make, params, X[tr], y[tr], X[te])
    return macro_f1(y, pred)


def tune(name, X, y, g, trials):
    make, space = MODELS[name]
    if space is None:  # TabPFN 격자
        best = max(TABPFN_GRID, key=lambda p: inner_score(make, p, X, y, g))
        return best
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=SEED))
    study.optimize(lambda t: inner_score(make, space(t), X, y, g), n_trials=trials)
    return space(optuna.trial.FixedTrial(study.best_params))


# ---------------------------------------------------------------- 신뢰구간
def boot_ci(y, preds, groups, ref=None):
    """환자를 복원추출해서 Macro F1 분포를 만든다. ref 가 있으면 (이 모델 - ref) 차이의 분포."""
    rng = np.random.default_rng(SEED)
    pats = np.unique(groups)
    idx_by = {p: np.where(groups == p)[0] for p in pats}
    vals = []
    for _ in range(N_BOOT):
        pick = rng.choice(pats, size=len(pats), replace=True)
        idx = np.concatenate([idx_by[p] for p in pick])
        v = macro_f1(y[idx], preds[idx])
        if ref is not None:
            v -= macro_f1(y[idx], ref[idx])
        vals.append(v)
    return np.percentile(vals, [2.5, 97.5])


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", default=os.path.join("work", "features.csv"))
    ap.add_argument("--models", nargs="+", default=list(MODELS))
    ap.add_argument("--trials", type=int, default=20)
    args = ap.parse_args()

    from sklearn.metrics import balanced_accuracy_score, confusion_matrix, precision_score, recall_score
    from sklearn.model_selection import StratifiedGroupKFold

    rows, X, y, groups, adult = load(args.features)
    folds = list(StratifiedGroupKFold(n_splits=N_FOLDS, shuffle=True, random_state=SEED).split(X, y, groups))

    results = {}
    chosen = {}
    for name in args.models:
        make, _ = MODELS[name]
        for tag in ("기본", "튜닝"):
            t0 = time.time()
            pred = np.full(len(y), -1)
            chosen.setdefault(name, [])
            try:
                for k, (tr, te) in enumerate(folds, 1):
                    params = None
                    if tag == "튜닝":
                        params = tune(name, X[tr], y[tr], groups[tr], args.trials)
                        chosen[name].append(params)
                    pred[te] = fit_predict(make, params, X[tr], y[tr], X[te])
                    if tag == "튜닝":
                        print(f"    {name} fold {k} 튜닝 완료", flush=True)
            except Exception as e:
                print(f"[실패] {name} {tag}: {type(e).__name__}: {str(e)[:200]}")
                continue
            results[f"{name}-{tag}"] = pred
            print(f"  {name}-{tag} 완료 ({time.time() - t0:.0f}초)", flush=True)

    if not results:
        return
    best = max(results, key=lambda n: macro_f1(y, results[n]))
    print("\n=== 결과 (5-fold 시험 예측 합산, 신뢰구간은 환자 단위 부트스트랩 95%) ===")
    print(f"{'모델':16s} {'Macro F1':>9s} {'95% 구간':>15s} {'Bal.Acc':>8s} {'VT 재현':>8s} {'VT 정밀':>8s}   {best} 대비 차이 95% 구간")
    for name, p in results.items():
        lo, hi = boot_ci(y, p, groups)
        vt_r = recall_score(y, p, labels=[2], average=None, zero_division=0)[0]
        vt_p = precision_score(y, p, labels=[2], average=None, zero_division=0)[0]
        diff = "" if name == best else "[{:+.3f}, {:+.3f}]".format(*boot_ci(y, p, groups, ref=results[best]))
        print(f"{name:16s} {macro_f1(y, p):9.3f}  [{lo:.3f}, {hi:.3f}] {balanced_accuracy_score(y, p):8.3f} "
              f"{vt_r:8.3f} {vt_p:8.3f}   {diff}")

    print("\n(차이 구간이 0을 포함하면, 1등과의 차이가 우연일 수 있다는 뜻)")

    for name in [n for n in results if n.endswith("튜닝")]:
        print(f"\n=== 혼동행렬: {name} (행=정답, 열=예측, {LABELS}) ===")
        print(confusion_matrix(y, results[name], labels=[0, 1, 2]))

    print("\n=== fold 별로 고른 설정 (일부) ===")
    for name, plist in chosen.items():
        for k, p in enumerate(plist, 1):
            short = {kk: (round(v, 3) if isinstance(v, float) else v) for kk, v in (p or {}).items()}
            print(f"  {name} fold {k}: {short}")

    out = os.path.join("work", "oof_tuned.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["record", "group", "label"] + list(results))
        for i, r in enumerate(rows):
            w.writerow([r["record"], r["group"], r["label"]] + [LABELS[results[n][i]] for n in results])
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
