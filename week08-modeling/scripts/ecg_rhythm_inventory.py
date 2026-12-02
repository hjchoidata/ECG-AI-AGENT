"""
정답지(.atr)에 어떤 리듬이 얼마나 있는지 세기 (8주차)

.atr 에는 박동 위치 말고도 "여기서부터 리듬이 바뀐다"는 표시가 있다.
  기호 '+' 와 aux "(AVNRT", "(VT", "(N", "(/V" ...  → 그 시점부터 해당 리듬
이걸 이어 붙여서 리듬별 총 시간을 센다. 세그먼트 라벨을 어떻게 붙일지 정하기 위한 조사.

사용법:
    python ecg_rhythm_inventory.py

출력은 집계만 (리듬별 총 시간, 레코드 수, 10초 조각 개수, 그룹별).
"""
import sys
from collections import defaultdict

import ecg_pipeline as P

WIN_SEC = 10.0


def rhythm_spans(record):
    import wfdb

    hdr = wfdb.rdheader(str(P.DATA_DIR / record))
    fs, total = float(hdr.fs), int(hdr.sig_len)
    ann = wfdb.rdann(str(P.DATA_DIR / record), "atr")
    marks = [(s, a.strip()) for s, sym, a in zip(ann.sample, ann.symbol, ann.aux_note)
             if sym == "+" and a.strip().startswith("(")]
    spans = []
    for i, (s, a) in enumerate(marks):
        e = marks[i + 1][0] if i + 1 < len(marks) else total
        spans.append((a[1:].rstrip("\x00"), s, e))
    # 첫 리듬 표시 전 구간
    if marks and marks[0][0] > 0:
        spans.insert(0, ("(표시 없음)", 0, marks[0][0]))
    if not marks:
        spans.append(("(표시 없음)", 0, total))
    return spans, fs


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    records = sorted(p.stem for p in P.DATA_DIR.glob("*.hea"))
    sec = defaultdict(float)
    recs = defaultdict(set)
    wins = defaultdict(int)
    grp_sec = defaultdict(lambda: defaultdict(float))
    for rec in records:
        grp = "성인" if rec.startswith("x1") else "소아"
        try:
            spans, fs = rhythm_spans(rec)
        except Exception as e:
            print(f"{rec}: ERROR {type(e).__name__}")
            continue
        for r, s, e in spans:
            d = (e - s) / fs
            sec[r] += d
            recs[r].add(rec)
            wins[r] += int(d // WIN_SEC)
            grp_sec[r][grp] += d

    print(f"{'리듬':14s} {'총 시간(초)':>10s} {'레코드 수':>8s} {'10초 조각':>9s}   소아(초)  성인(초)")
    for r in sorted(sec, key=lambda k: -sec[k]):
        print(f"{r:14s} {sec[r]:10.0f} {len(recs[r]):8d} {wins[r]:9d}   "
              f"{grp_sec[r]['소아']:7.0f}  {grp_sec[r]['성인']:7.0f}")


if __name__ == "__main__":
    main()
