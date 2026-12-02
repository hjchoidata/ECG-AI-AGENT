"""
유도(lead)별 R-peak 비교 (7주차)

성인 VT 기록에서 II 유도로는 박동을 대부분 놓쳐서,
표면 12유도 각각으로 R-peak 를 찾아 .atr 정답과 비교한다.

사용법:
    python ecg_lead_check.py                  # 성인(x1로 시작) 레코드, 앞 60초
    python ecg_lead_check.py --only x0 --seconds 60

화면: 레코드 x 유도 민감도 표 + 유도별 평균
"""
import argparse
import sys
from types import SimpleNamespace

import numpy as np

import ecg_pipeline as P

LEADS = ["I", "II", "III", "aVR", "aVL", "aVF", "V1", "V2", "V3", "V4", "V5", "V6"]
METHOD = ("neurokit", 0.2)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--only", default="x1")
    ap.add_argument("--method", default=METHOD[0])
    args = ap.parse_args()

    records = sorted(p.stem for p in P.DATA_DIR.glob("*.hea") if p.stem.startswith(args.only))
    print(f"방법: {args.method}  (값 = 민감도와 양성예측도 중 낮은 쪽)")
    print("record " + " ".join(f"{l:>6s}" for l in LEADS) + "   best")
    table = {l: [] for l in LEADS}
    for rec in records:
        work = P.check_record(rec)
        cells = []
        best = (None, -1)
        for lead in LEADS:
            opt = SimpleNamespace(seconds=args.seconds, min_rr=METHOD[1], method=args.method, lead=lead)
            try:
                P.step_load(rec, work, opt)
                P.step_filter(rec, work, opt)
                P.step_rpeak(rec, work, opt)
                chk = P.step_rpeak_check(rec, work, opt)
                if not chk.get("checked"):
                    cells.append(f"{'-':>6s}")
                    continue
                s = min(chk["sensitivity"], chk["positive_predictivity"])
                table[lead].append(s)
                cells.append(f"{s:6.3f}")
                if s > best[1]:
                    best = (lead, s)
            except Exception:
                cells.append(f"{'ERR':>6s}")
        print(f"{rec:6s} " + " ".join(cells) + f"   {best[0]} {best[1]:.3f}")

    print("\n유도별 평균 (민감도와 양성예측도 중 낮은 값):")
    for lead in LEADS:
        if table[lead]:
            print(f"  {lead:4s} {np.mean(table[lead]):.3f}")


if __name__ == "__main__":
    main()
