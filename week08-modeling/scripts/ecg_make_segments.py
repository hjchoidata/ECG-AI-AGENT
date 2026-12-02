"""
10초 세그먼트 만들기 (8주차)

정답지(.atr)의 리듬 표시로 10초(9770샘플) 조각을 자르고 라벨을 붙인다.
결과는 3주차에 정한 형식 그대로: record,start_sample,end_sample,label,split

규칙
  1. 조각 전체가 "하나의 리듬 구간" 안에 있어야 한다 (리듬이 바뀌는 곳을 걸치면 버림)
  2. 리듬 -> 라벨 (LABEL_MAP). 여기 없는 리듬은 쓰지 않는다 (애매한 건 일단 뺌)
  3. 조각 안에 카테터 자극 박동('/')이 하나라도 있으면 버림
  4. 정상(N) 조각은 레코드당 최대 N_PER_RECORD 개 (한 레코드가 데이터를 독차지하지 않게)
  5. train/val/test 는 레코드 단위로 나눔 (같은 사람이 두 곳에 들어가면 누수)

사용법:
    python ecg_make_segments.py
결과:
    work/segments.csv
    화면: 3주차 검사 규칙 통과 여부 + 라벨별/분할별/그룹별 개수 (집계만)
"""
import csv
import sys
from collections import Counter, defaultdict

import numpy as np

import ecg_pipeline as P

WIN = 9770  # 977Hz x 10초 (3주차 규칙)

LABEL_MAP = {
    "N": "NON_TACHY",
    "AVRT": "SVT",
    "AVNRT": "SVT",
    "AFL": "SVT",
    "EAT": "SVT",
    "VT": "VT",
}
# 라벨 근거: 2019 ESC SVT 가이드라인 (Eur Heart J 2020;41:655-720), 3장 정의
#   - SVT = 히스속 또는 그 위 조직이 관여하는 빈맥 → AVRT, AVNRT, 심방조동(AFL), 국소 심방빈맥(EAT) 포함
#   - "These Guidelines do not cover AF" → 심방세동(AFIB)은 SVT에서 제외 (2015 ACC/AHA/HRS도 동일)
# 일부러 뺀 것
#   /A /V   카테터 자극 리듬 (의사가 만든 리듬)
#   AFIB    위 근거로 SVT 아님. 따로 클래스로 둘 만큼 양이 많지 않음 (5개 레코드)
#   A J B   뜻 확인 필요
#   IVR     느린 심실 리듬 (빈맥 아님)
#   표시 없음
N_PER_RECORD = 15

# 빈맥 조각 검증 (8주차 추가)
# 리듬 시작 표시('+')만 믿고 자르면, 다음 표시가 늦게 나올 때 리듬이 끝난 구간까지 같은 라벨이 붙는다.
# (첫 시도에서 VT 조각의 심박수 중앙값이 64bpm 으로 나와서 발견)
# 그래서 조각 안 박동 하나하나에 붙은 리듬 표시(aux)로 다시 확인한다.
BEAT_AUX = {"VT": {"VT"}, "SVT": {"AVRT", "AVNRT", "AFL", "EAT"}}
TACHY_AUX = {"VT", "AVRT", "AVNRT", "AFL", "EAT", "AFIB"}
MIN_BEATS = 15        # 10초에 15개 = 90bpm. 빈맥 조각이면 이보다 많아야 함
MIN_PURITY = 0.8      # 조각 안 박동의 80% 이상이 해당 리듬 표시
SPLIT_PATTERN = ["train", "train", "train", "val", "test"]
DROPPED = Counter()


def segments_for(record):
    import wfdb

    hdr = wfdb.rdheader(str(P.DATA_DIR / record))
    total = int(hdr.sig_len)
    ann = wfdb.rdann(str(P.DATA_DIR / record), "atr")
    paced = np.array([s for s, sym in zip(ann.sample, ann.symbol) if sym in P.PACED_SYMBOLS])
    marks = [(int(s), a.strip()[1:].rstrip("\x00"))
             for s, sym, a in zip(ann.sample, ann.symbol, ann.aux_note)
             if sym == "+" and a.strip().startswith("(")]
    beats = [(int(s), a.strip().rstrip("\x00")) for s, sym, a in zip(ann.sample, ann.symbol, ann.aux_note)
             if sym not in P.NON_BEAT_SYMBOLS and sym not in P.PACED_SYMBOLS]
    b_pos = np.array([b[0] for b in beats]) if beats else np.array([], dtype=int)
    b_aux = [b[1] for b in beats]

    out = []
    for i, (s, rhythm) in enumerate(marks):
        e = marks[i + 1][0] if i + 1 < len(marks) else total
        label = LABEL_MAP.get(rhythm)
        if not label:
            continue
        for start in range(s, e - WIN + 1, WIN):
            end = start + WIN
            if len(paced) and np.any((paced >= start) & (paced < end)):
                DROPPED["자극 박동 포함"] += 1
                continue
            idx = np.where((b_pos >= start) & (b_pos < end))[0]
            auxs = [b_aux[j] for j in idx]
            if label in BEAT_AUX:
                if len(auxs) < MIN_BEATS:
                    DROPPED[f"{label}: 박동 표시 {MIN_BEATS}개 미만"] += 1
                    continue
                purity = sum(a in BEAT_AUX[label] for a in auxs) / len(auxs)
                if purity < MIN_PURITY:
                    DROPPED[f"{label}: 해당 리듬 박동 {MIN_PURITY:.0%} 미만"] += 1
                    continue
            else:  # 정상 조각: 빈맥 박동이 하나라도 있으면 버림
                if any(a in TACHY_AUX for a in auxs):
                    DROPPED["N: 빈맥 박동 섞임"] += 1
                    continue
            out.append((start, end, label))
    # 정상 조각은 고르게 N_PER_RECORD 개까지만
    normal = [x for x in out if x[2] == "NON_TACHY"]
    if len(normal) > N_PER_RECORD:
        keep = set(np.linspace(0, len(normal) - 1, N_PER_RECORD).round().astype(int))
        normal = [x for j, x in enumerate(normal) if j in keep]
    return normal + [x for x in out if x[2] != "NON_TACHY"]


def assign_splits(rec_labels):
    """레코드를 주된 종류별로 묶고, 묶음마다 돌아가며 train/train/train/val/test."""
    def kind(rec):
        labs = rec_labels[rec]
        if labs["VT"]:
            return "VT"
        if labs["SVT"]:
            return "SVT"
        return "N"
    split = {}
    for k in ("VT", "SVT", "N"):
        recs = sorted(r for r in rec_labels if kind(r) == k)
        for i, r in enumerate(recs):
            split[r] = SPLIT_PATTERN[i % len(SPLIT_PATTERN)]
    return split


def check(rows):
    """3주차 segments_check 규칙을 그대로 옮긴 것."""
    res = []
    res.append(("조각 길이 9770", all(r["end_sample"] - r["start_sample"] == WIN for r in rows)))
    res.append(("라벨 3종", all(r["label"] in {"VT", "SVT", "NON_TACHY"} for r in rows)))
    res.append(("split 3종", all(r["split"] in {"train", "val", "test"} for r in rows)))
    s = defaultdict(set)
    for r in rows:
        s[r["record"]].add(r["split"])
    res.append(("레코드 단위 분할 (누수 없음)", all(len(v) == 1 for v in s.values())))
    return res


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    records = sorted(p.stem for p in P.DATA_DIR.glob("*.hea"))
    per_rec = {}
    for rec in records:
        try:
            per_rec[rec] = segments_for(rec)
        except Exception as e:
            print(f"{rec}: ERROR {type(e).__name__}")
    rec_labels = {r: Counter(x[2] for x in segs) for r, segs in per_rec.items() if segs}
    split = assign_splits(rec_labels)

    rows = []
    for rec, segs in per_rec.items():
        for start, end, label in sorted(segs):
            rows.append({"record": rec, "start_sample": start, "end_sample": end,
                         "label": label, "split": split.get(rec, "train")})

    out = P.WORK_DIR / "segments.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["record", "start_sample", "end_sample", "label", "split"])
        w.writeheader()
        w.writerows(rows)

    print("=== 버린 조각 ===")
    for k, v in sorted(DROPPED.items()):
        print(f"  {k}: {v}")
    print()
    print("=== 3주차 규칙 검사 ===")
    for name, ok in check(rows):
        print(f"  {'✅' if ok else '❌'} {name}")

    print(f"\n=== 개수 (조각 {len(rows)}개, 레코드 {len(rec_labels)}개) ===")
    labels = ["NON_TACHY", "SVT", "VT"]
    print(f"{'':8s}" + "".join(f"{l:>11s}" for l in labels) + "   레코드 수")
    for sp in ("train", "val", "test"):
        c = Counter(r["label"] for r in rows if r["split"] == sp)
        nrec = len({r["record"] for r in rows if r["split"] == sp})
        print(f"{sp:8s}" + "".join(f"{c[l]:11d}" for l in labels) + f"   {nrec:6d}")

    print("\n=== 그룹별 (소아/성인) ===")
    for grp in ("소아", "성인"):
        g = [r for r in rows if (r["record"].startswith("x1")) == (grp == "성인")]
        c = Counter(r["label"] for r in g)
        print(f"{grp:6s}" + "".join(f"{c[l]:11d}" for l in labels))
    vt_recs = Counter(("성인" if r["record"].startswith("x1") else "소아")
                      for r in rows if r["label"] == "VT")
    print(f"\nVT 조각이 나온 곳: {dict(vt_recs)}")
    print("저장: work/segments.csv")


if __name__ == "__main__":
    main()
