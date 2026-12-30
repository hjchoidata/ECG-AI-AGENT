"""
레코드 하나에서 빈맥 사건 찾기 (9주차, DSH 도구용 / 10주차: 규칙 C 로 변경)

사용법:
    python ecg_detect.py --record x0014

하는 일
  1. 이 환자를 뺀 나머지 환자의 10초 조각(work/features.csv)으로 LightGBM, TabPFN, 로지스틱 회귀 학습
     (자기 자신으로 학습한 모델로 자기를 맞히면 점수가 부풀려지므로)
  2. 기록 전체를 2초씩 밀며 10초 창 분류
  3. [10주차 규칙 C] 세 모델 중 2개 이상이 같은 빈맥이라고 2창 이상 이어지면 "경보",
     경보가 아닌데 한 모델이라도 VT 라고 하면 "검토 필요" (VT 보호). SVT 한 표는 무시
     (합치기 적용 후 규칙 B 대비: 검토 필요 12.57 -> 5.31/시간, 조용히 지나간 VT 37 -> 32,
      VT 사건 35 -> 49/99 찾음. 대신 헛경보 1.68 -> 2.11/시간)
  3-1. [10주차] 같은 종류 사건이 시간상 겹치거나 맞닿으면 하나로 합친다 (창 겹침으로 생긴 쪼개짐 제거)
  4. JSON 출력 + work/<레코드>/detect.json 저장 (출구 필터가 읽음)

출력 등급: 사건 시각은 L1(개인 단위)이다. 로컬 모델에게만 주고, 외부로는 ecg_export.py 집계만 나간다.
"""
import argparse
import json
import os
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
os.environ.setdefault("TABPFN_MODEL_VERSION", "v2")

import ecg_pipeline as P  # noqa: E402
from ecg_detect_eval import MIN_RUN, TACHY, WIN, merge_events, record_windows, runs  # noqa: E402
from ecg_train_compare import LABELS, SEED, load  # noqa: E402

MAX_LIST = 20  # 대화에 넣는 사건 목록 최대 개수 (로컬 모델 컨텍스트 보호)


def detect(record):
    import torch
    from lightgbm import LGBMClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from tabpfn import TabPFNClassifier

    work = P.check_record(record)
    feat_path = P.WORK_DIR / "features.csv"
    if not feat_path.exists():
        raise P.StepError("missing work/features.csv", "run ecg_make_segments.py and ecg_features.py first")
    rows, X, y, groups, _ = load(str(feat_path))
    keep = groups != record
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    lgb = LGBMClassifier(random_state=SEED, verbose=-1).fit(X[keep], y[keep])
    tab = TabPFNClassifier(device=dev, random_state=SEED).fit(X[keep], y[keep])
    logi = make_pipeline(SimpleImputer(strategy="median"), StandardScaler(),
                         LogisticRegression(max_iter=2000)).fit(X[keep], y[keep])

    starts, W, fs, total = record_windows(record)
    pl = np.array([LABELS[i] for i in lgb.predict(W)])
    pt = np.array([LABELS[int(i)] for i in np.asarray(tab.predict(W)).ravel()])
    po = np.array([LABELS[i] for i in logi.predict(W)])
    votes = np.stack([pl, pt, po])
    maj = np.array(["NON"] * len(pl), dtype=object)
    for lab in TACHY:
        maj[(votes == lab).sum(axis=0) >= 2] = lab
    review = np.where((maj == "NON") & (votes == "VT").any(axis=0), "REVIEW", "NON")

    alarms = merge_events([e for lab in TACHY for e in runs(maj, starts, lab, MIN_RUN)])
    reviews = merge_events(runs(review, starts, "REVIEW", MIN_RUN))
    to_list = lambda evs, typed: [
        ({"type": lab} if typed else {}) | {"start_sec": round(e0 / fs, 1), "end_sec": round(e1 / fs, 1)}
        for e0, e1, lab, _ in evs
    ]
    # [12주차] 로컬 검토 화면용: 사건 안의 창에서 모델마다 몇 번 같은 의견이었나 (L1, 로컬 전용)
    def with_votes(evs, items):
        for (e0, e1, lab, _), it in zip(evs, items):
            s = np.asarray(starts)
            inside = (s >= e0) & (s + WIN <= e1)
            want = "VT" if lab == "REVIEW" else lab
            it["votes"] = {"windows": int(inside.sum()), "LightGBM": int((pl[inside] == want).sum()),
                           "TabPFN": int((pt[inside] == want).sum()), "Logistic": int((po[inside] == want).sum())}
        return items

    vt = sum(1 for e in alarms if e[2] == "VT")
    svt = sum(1 for e in alarms if e[2] == "SVT")
    if vt:
        overall = "VT 의심 구간 있음"
    elif svt:
        overall = "SVT 의심 구간 있음"
    elif reviews:
        overall = "경보는 없지만 의료진 검토가 필요한 구간 있음"
    else:
        overall = "빈맥 경보 없음"

    result = {
        "monitored_min": round(total / fs / 60, 1),
        "windows": int(len(starts)),
        "vt_alarm_count": vt,
        "svt_alarm_count": svt,
        "review_count": len(reviews),
        "alarms": with_votes(alarms, to_list(alarms, True))[:MAX_LIST],
        "review_needed": with_votes(reviews, to_list(reviews, False))[:MAX_LIST],
        "labels": {"overall": overall},
        "label_note": ("리듬 분류에 따른 경보이며 진단이나 응급도 판단이 아님. "
                       "세 모델(LightGBM, TabPFN, 로지스틱 회귀) 중 2개 이상이 같은 빈맥이라고 할 때 경보, "
                       "경보가 아닌데 한 모델이라도 VT 라고 하면 검토 필요. "
                       "이 환자를 뺀 나머지 환자로 학습한 모델"),
    }
    with open(work / "detect.json", "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
    return result


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", required=True)
    args = ap.parse_args()
    out = {"ok": True, "step": "detect", "record": args.record}
    try:
        out["result"] = detect(args.record)
    except P.StepError as e:
        out = {"ok": False, "step": "detect", "record": args.record, "error": str(e), "hint": e.hint}
    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        for base in (str(P.HERE), P.HERE.as_posix()):
            msg = msg.replace(base, "<lab>")
        out = {"ok": False, "step": "detect", "record": args.record, "error": msg, "hint": "unexpected error"}
    print(json.dumps(out, indent=2, ensure_ascii=False))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
