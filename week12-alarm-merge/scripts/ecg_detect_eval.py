"""
사건 탐지 평가 (9주차, 10주차에 규칙 C 추가)

8주차 분류기를 "기록 전체"에 적용해서, VT/SVT 사건을 얼마나 찾고 헛경보를 얼마나 내는지 잰다.

순서
  1. 8주차와 같은 환자 단위 5-fold. fold 마다 학습 환자의 10초 조각(features.csv)으로 모델 학습
  2. 시험 환자의 기록 전체를 2초씩 밀며 10초 창마다 특징 → 예측
  3. 같은 빈맥 판정이 MIN_RUN 창 이상 이어지면 "경보 사건"
  4. 정답지의 리듬 구간(VT, SVT)과 비교
       - 겹치기만 하면 맞힌 것 (ANSI/AAMI EC38/EC57 의 AF·VF 사건 비교 방식, PhysioNet epicmp)
       - 사건 민감도  = 찾은 정답 사건 / 전체 정답 사건
       - 사건 양성예측도 = 정답과 겹친 경보 / 판단 대상 경보
       - 시간당 헛경보 = 정상 구간에서 울린 경보 / 모니터링 시간
  5. 경보 규칙 두 가지 비교
       A. LightGBM 단독
       B. 2차 의견: LightGBM 과 TabPFN 이 같은 빈맥이라고 할 때만 경보,
          한쪽만 빈맥이라고 하면 "검토 필요" (경보 아님, 따로 셈)
       C. [10주차] 3모델 다수결: LightGBM + TabPFN + 로지스틱 회귀
          - 경보: 세 모델 중 2개 이상이 같은 빈맥이라고 할 때
          - 검토 필요: 경보가 아닌데 한 모델이라도 VT 라고 할 때 (VT 보호)
          - 한 모델만 SVT 라고 하는 창은 검토로 올리지 않는다

[10주차] 규칙 C 를 결과 보기 전에 정한 이유 (2026-12-16 기록)
  - 세 번째 모델은 로지스틱 회귀. 8주차 점수(0.867)는 CatBoost(0.913)보다 낮지만
    LightGBM·XGBoost·CatBoost 는 같은 트리 부스팅 계열이라 같은 곳에서 같이 틀리기 쉽다.
    다수결은 틀리는 곳이 달라야 효과가 있으므로 계열이 다른 모델을 고른다.
    8주차 VT 재현율도 로지스틱 0.875 > CatBoost 0.750 > XGBoost 0.688.
  - 다른 세 번째 모델은 돌려 보지 않는다 (결과를 보고 고르면 이 39명에 맞춰지므로)
  - VT 는 놓치면 더 위험하므로 한 표만 있어도 검토로, SVT 는 다수결만 따른다
  - 목표: B 의 "검토 필요" 시간당 18.75건을 줄이되, 검토도 경보도 없이 지나간 VT 가 늘지 않을 것

미리 정한 값 (결과 보기 전)
  STEP_SEC = 2, MIN_RUN = 2 (창 2개 = 약 12초 이상 이어져야 경보)
  판단 제외 구간: 자극 리듬(/A /V), AFIB, IVR, A J B, 표시 없음
    → 이 구간에서 울린 경보는 맞음/헛경보 어느 쪽에도 넣지 않고 따로 센다

[10주차] 사건 합치기 (결과 보기 전에 정함, 2026-12-16)
  창이 10초인데 2초씩 움직여서, 중간에 창 하나만 정상으로 튀어도 한 사건이
  시간이 겹치는 여러 경보로 쪼개졌다 (예: SVT 4~16초, 10~22초, 20~262초, 260~296초).
  규칙: 같은 종류(SVT/VT/검토)의 사건이 시간상 겹치거나 맞닿으면 하나로 합친다.
        종류가 다르면 합치지 않는다. "몇 초 이내" 같은 조정값은 두지 않는다.
  경보 시각은 합친 사건들 중 가장 이른 경보 시각.

[10주차] 창 특징 저장: work/<레코드>/windows.npz (로컬 전용, L1)
  처음 한 번만 오래 걸리고, 다시 돌릴 때는 저장한 특징을 읽는다

사용법 (ecg-lab 폴더, ollama stop qwen3:8b 먼저)
    python ecg_detect_eval.py
결과
    화면: 집계만
    work/detect_events.csv: 사건 목록 (레코드, 시각 포함 → 로컬 전용)
"""
import csv
import os
import sys
import time
import warnings

import numpy as np

warnings.filterwarnings("ignore")
os.environ.setdefault("TABPFN_MODEL_VERSION", "v2")

import ecg_features as F          # noqa: E402
import ecg_make_segments as M     # noqa: E402
import ecg_pipeline as P          # noqa: E402
from ecg_train_compare import FEATURES, LABELS, N_FOLDS, SEED, load  # noqa: E402

WIN = 9770
STEP_SEC = 2.0
MIN_RUN = 2
TACHY = ("SVT", "VT")


# ------------------------------------------------------------------ 특징
def window_features(x2, pk2, x1, pk1, fs, a, b):
    f = F.features_for(x2, pk2, fs, a, b)
    if x1 is not None:
        seg1 = x1[a:b]
        p1 = pk1[(pk1 >= a) & (pk1 < b)] - a
        f["v1_amp_mv"] = float(np.percentile(seg1, 99) - np.percentile(seg1, 1))
        f["v1_skew"] = float(F.skew(seg1))
        f["v1_qrs_width_ms"] = F.qrs_width_ms(seg1, p1, fs)
    else:
        f["v1_amp_mv"] = f["v1_skew"] = f["v1_qrs_width_ms"] = np.nan
    return [f[k] for k in FEATURES]


def record_windows(rec):
    cache = os.path.join("work", rec, "windows.npz")
    if os.path.exists(cache):
        z = np.load(cache)
        return z["starts"], z["X"], float(z["fs"]), int(z["total"])
    starts, X, fs, total = _record_windows(rec)
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    np.savez(cache, starts=starts, X=X, fs=fs, total=total)
    return starts, X, fs, total


def _record_windows(rec):
    ii, fs = F.read_lead(rec, "II")
    x2, pk2 = F.clean_and_peaks(ii, fs)
    v1, _ = F.read_lead(rec, "V1")
    x1, pk1 = F.clean_and_peaks(v1, fs) if v1 is not None else (None, None)
    step = int(STEP_SEC * fs)
    starts = np.arange(0, len(x2) - WIN + 1, step)
    X = np.array([window_features(x2, pk2, x1, pk1, fs, a, a + WIN) for a in starts], dtype=float)
    return starts, X, fs, len(x2)


# ------------------------------------------------------------------ 정답 구간
def reference(rec, total):
    import wfdb
    ann = wfdb.rdann(str(P.DATA_DIR / rec), "atr")
    marks = [(int(s), a.strip()[1:].rstrip("\x00"))
             for s, sym, a in zip(ann.sample, ann.symbol, ann.aux_note)
             if sym == "+" and a.strip().startswith("(")]
    ref, dont = [], []
    if not marks or marks[0][0] > 0:
        dont.append((0, marks[0][0] if marks else total))
    for i, (s, r) in enumerate(marks):
        e = marks[i + 1][0] if i + 1 < len(marks) else total
        lab = M.LABEL_MAP.get(r)
        if lab in TACHY:
            ref.append((s, e, lab))
        elif lab != "NON_TACHY":
            dont.append((s, e))
    return ref, dont


# ------------------------------------------------------------------ 사건 만들기
def runs(labels, starts, want, min_run):
    out, i = [], 0
    n = len(labels)
    while i < n:
        if labels[i] == want:
            j = i
            while j + 1 < n and labels[j + 1] == want:
                j += 1
            if j - i + 1 >= min_run:
                out.append((int(starts[i]), int(starts[j]) + WIN, want, int(starts[i + min_run - 1]) + WIN))
            i = j + 1
        else:
            i += 1
    return out  # (시작, 끝, 라벨, 경보 시각)


def merge_events(events):
    """같은 종류 사건이 겹치거나 맞닿으면 하나로 합친다."""
    out = []
    for lab in sorted({e[2] for e in events}):
        evs = sorted((e for e in events if e[2] == lab), key=lambda e: e[0])
        cur = None
        for e0, e1, l, a in evs:
            if cur and e0 <= cur[1]:
                cur = (cur[0], max(cur[1], e1), l, min(cur[3], a))
            else:
                if cur:
                    out.append(cur)
                cur = (e0, e1, l, a)
        if cur:
            out.append(cur)
    return sorted(out, key=lambda e: e[0])


def overlap(a0, a1, b0, b1):
    return max(0, min(a1, b1) - max(a0, b0))


def score(events, ref, dont, fs):
    """사건 단위 채점."""
    res = {"tp_ev": 0, "conf_ev": 0, "dc_ev": 0, "fa_ev": 0, "lat": [],
           "ref_hit": {"SVT": 0, "VT": 0}, "ref_tot": {"SVT": 0, "VT": 0},
           "ref_hit_long": {"SVT": 0, "VT": 0}, "ref_tot_long": {"SVT": 0, "VT": 0}}
    for e0, e1, lab, alert in events:
        if any(overlap(e0, e1, r0, r1) > 0 and rl == lab for r0, r1, rl in ref):
            res["tp_ev"] += 1
        elif any(overlap(e0, e1, r0, r1) > 0 for r0, r1, rl in ref):
            res["conf_ev"] += 1            # 빈맥은 맞는데 종류(SVT/VT)를 혼동
        elif sum(overlap(e0, e1, d0, d1) for d0, d1 in dont) >= 0.5 * (e1 - e0):
            res["dc_ev"] += 1              # 판단 제외 구간
        else:
            res["fa_ev"] += 1              # 정상 구간 헛경보
    for r0, r1, rl in ref:
        long_ = (r1 - r0) / fs >= 12
        res["ref_tot"][rl] += 1
        res["ref_tot_long"][rl] += long_
        hits = [alert for e0, e1, lab, alert in events if lab == rl and overlap(e0, e1, r0, r1) > 0]
        if hits:
            res["ref_hit"][rl] += 1
            res["ref_hit_long"][rl] += long_
            res["lat"].append((min(hits) - r0) / fs)
    return res


def merge(total, part):
    for k, v in part.items():
        if isinstance(v, dict):
            for kk, vv in v.items():
                total[k][kk] = total[k].get(kk, 0) + vv
        elif isinstance(v, list):
            total[k] += v
        else:
            total[k] = total.get(k, 0) + v


def silent_vt(ref, alarm_events, review_events):
    """경보도 검토도 겹치지 않은 정답 VT 사건 수 (조용히 지나간 VT)."""
    n = 0
    for r0, r1, rl in ref:
        if rl != "VT":
            continue
        if not any(overlap(e0, e1, r0, r1) > 0 for e0, e1, _l, _a in list(alarm_events) + list(review_events)):
            n += 1
    return n


def empty():
    return {"tp_ev": 0, "conf_ev": 0, "dc_ev": 0, "fa_ev": 0, "lat": [],
            "ref_hit": {"SVT": 0, "VT": 0}, "ref_tot": {"SVT": 0, "VT": 0},
            "ref_hit_long": {"SVT": 0, "VT": 0}, "ref_tot_long": {"SVT": 0, "VT": 0}}


# ------------------------------------------------------------------ 메인
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    import torch
    from lightgbm import LGBMClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.model_selection import StratifiedGroupKFold
    from tabpfn import TabPFNClassifier

    rows, X, y, groups, adult = load(os.path.join("work", "features.csv"))
    folds = list(StratifiedGroupKFold(n_splits=N_FOLDS, shuffle=True, random_state=SEED).split(X, y, groups))
    dev = "cuda" if torch.cuda.is_available() else "cpu"

    rules = {"A. LightGBM 단독": empty(), "B. 2차 의견(둘 다 동의)": empty(), "C. 3모델 다수결": empty()}
    review_events = 0
    review_c = 0
    silent = {"A": 0, "B": 0, "C": 0}
    hours = 0.0
    out_rows = []
    t0 = time.time()

    for k, (tr, te) in enumerate(folds, 1):
        lgb = LGBMClassifier(random_state=SEED, verbose=-1).fit(X[tr], y[tr])
        tab = TabPFNClassifier(device=dev, random_state=SEED).fit(X[tr], y[tr])
        logi = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                             LogisticRegression(max_iter=2000)).fit(X[tr], y[tr])
        for rec in sorted(set(groups[te])):
            starts, W, fs, total = record_windows(rec)
            pl = np.array([LABELS[i] for i in lgb.predict(W)])
            pt = np.array([LABELS[int(i)] for i in np.asarray(tab.predict(W)).ravel()])
            agree = np.where((pl == pt) & np.isin(pl, TACHY), pl, "NON")
            review = np.where((pl != pt) & (np.isin(pl, TACHY) | np.isin(pt, TACHY)), "REVIEW", "NON")
            po = np.array([LABELS[i] for i in logi.predict(W)])
            votes = np.stack([pl, pt, po])
            maj = np.array(["NON"] * len(pl), dtype=object)
            for lab in TACHY:
                maj[(votes == lab).sum(axis=0) >= 2] = lab
            review3 = np.where((maj == "NON") & (votes == "VT").any(axis=0), "REVIEW", "NON")
            ref, dont = reference(rec, total)
            hours += total / fs / 3600

            ev_a = merge_events([e for lab in TACHY for e in runs(pl, starts, lab, MIN_RUN)])
            ev_b = merge_events([e for lab in TACHY for e in runs(agree, starts, lab, MIN_RUN)])
            ev_r = merge_events(runs(review, starts, "REVIEW", MIN_RUN))
            ev_c = merge_events([e for lab in TACHY for e in runs(maj, starts, lab, MIN_RUN)])
            ev_r3 = merge_events(runs(review3, starts, "REVIEW", MIN_RUN))
            merge(rules["C. 3모델 다수결"], score(ev_c, ref, dont, fs))
            review_c += len(ev_r3)
            silent["A"] += silent_vt(ref, ev_a, [])
            silent["B"] += silent_vt(ref, ev_b, ev_r)
            silent["C"] += silent_vt(ref, ev_c, ev_r3)
            merge(rules["A. LightGBM 단독"], score(ev_a, ref, dont, fs))
            merge(rules["B. 2차 의견(둘 다 동의)"], score(ev_b, ref, dont, fs))
            review_events += len(ev_r)
            for rule, evs in (("A", ev_a), ("B", ev_b), ("REVIEW", ev_r), ("C", ev_c), ("REVIEW_C", ev_r3)):
                for e0, e1, lab, alert in evs:
                    out_rows.append([rec, rule, lab, round(e0 / fs, 1), round(e1 / fs, 1)])
            print(f"  fold {k} {rec}: 창 {len(starts)}개, 정답 빈맥 사건 {len(ref)}개, "
                  f"경보 A {len(ev_a)} / B {len(ev_b)} / C {len(ev_c)}, 검토 B {len(ev_r)} / C {len(ev_r3)}  ({time.time() - t0:.0f}초)", flush=True)

    print(f"\n=== 사건 탐지 결과 [같은 종류 겹침 합치기 적용] (환자 39명, 모니터링 {hours:.1f}시간, 5-fold 시험 예측 합산) ===")
    print(f"{'규칙':24s} {'SVT 민감도':>10s} {'VT 민감도':>10s} {'양성예측도':>10s} {'헛경보/시간':>11s} "
          f"{'종류 혼동':>9s} {'판단 제외':>9s} {'경보 지연 중앙값':>15s}")
    for name, r in rules.items():
        judged = r["tp_ev"] + r["conf_ev"] + r["fa_ev"]
        ppv = r["tp_ev"] / judged if judged else float("nan")
        s_svt = f"{r['ref_hit']['SVT']}/{r['ref_tot']['SVT']}"
        s_vt = f"{r['ref_hit']['VT']}/{r['ref_tot']['VT']}"
        lat = f"{np.median(r['lat']):.1f}초" if r["lat"] else "-"
        print(f"{name:24s} {s_svt:>10s} {s_vt:>10s} {ppv:10.3f} {r['fa_ev'] / hours:11.2f} "
              f"{r['conf_ev']:9d} {r['dc_ev']:9d} {lat:>15s}")
    print("\n(12초 이상 지속된 정답 사건만 셀 때)")
    for name, r in rules.items():
        print(f"  {name:24s} SVT {r['ref_hit_long']['SVT']}/{r['ref_tot_long']['SVT']}, "
              f"VT {r['ref_hit_long']['VT']}/{r['ref_tot_long']['VT']}")
    print(f"\n'검토 필요' 사건  B: {review_events}개 ({review_events / hours:.2f}개/시간)"
          f"  C: {review_c}개 ({review_c / hours:.2f}개/시간)")
    print(f"경보도 검토도 없이 지나간 정답 VT  A: {silent['A']}  B: {silent['B']}  C: {silent['C']}")

    out = os.path.join("work", "detect_events.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["record", "rule", "label", "start_sec", "end_sec"])
        w.writerows(out_rows)
    print(f"저장: {out} (로컬 전용)")


if __name__ == "__main__":
    main()
