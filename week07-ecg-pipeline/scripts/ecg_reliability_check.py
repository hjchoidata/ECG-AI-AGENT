"""
R-peak 자기 점검 검증 (7주차)

자기 점검("R-peak 신뢰 낮음")이 정말 나쁜 레코드를 잡는지, .atr 정답과 맞춰본다.
    - 자기 점검은 정답 없이 계산 (실제 사용 때와 같은 조건)
    - 정답 비교(민감도)는 채점용으로만 사용

사용법:
    python ecg_reliability_check.py            # 전 레코드, 앞 60초
    python ecg_reliability_check.py --seconds 0  # 전체 길이 (0 = 전체)
"""
import argparse
import sys
from types import SimpleNamespace

import numpy as np

import ecg_pipeline as P

BAD = 0.90  # 민감도가 이보다 낮으면 "실제로 나쁜 레코드"로 채점


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    args = ap.parse_args()
    seconds = args.seconds if args.seconds > 0 else 1e9

    records = sorted(p.stem for p in P.DATA_DIR.glob("*.hea"))
    print("record  신뢰도  빈구간비율  최장빈구간  |  정답 민감도  판정")
    tally = {"잘 잡음": 0, "놓침": 0, "헛경보": 0, "정상 통과": 0}
    for rec in records:
        work = P.check_record(rec)
        opt = SimpleNamespace(seconds=seconds, min_rr=P.PEAK_RULES["min_rr_sec"], method="neurokit")
        try:
            for step in ("load", "filter", "rpeak"):
                P.STEPS[step](rec, work, opt)
            chk = P.step_rpeak_check(rec, work, opt)
            feat = P.step_features(rec, work, opt)
        except Exception as e:
            print(f"{rec:7s} ERROR {type(e).__name__}")
            continue
        if not chk.get("checked"):
            print(f"{rec:7s} {feat['rpeak_reliability']:4s}  {feat['gap_time_ratio']:9.3f}  "
                  f"{feat['longest_gap_sec']:8.2f}s  |  정답 없음")
            continue
        sens = chk["sensitivity"]
        flagged = feat["rpeak_reliability"] == "낮음"
        bad = sens < BAD
        verdict = ("잘 잡음" if flagged and bad else "놓침" if bad else
                   "헛경보" if flagged else "정상 통과")
        tally[verdict] += 1
        print(f"{rec:7s} {feat['rpeak_reliability']:4s}  {feat['gap_time_ratio']:9.3f}  "
              f"{feat['longest_gap_sec']:8.2f}s  |  {sens:10.3f}  {verdict}")

    print("\n=== 요약 ===")
    print(f"실제로 나쁜 레코드(민감도 < {BAD}) 중 경고한 것: 잘 잡음 {tally['잘 잡음']}, 놓침 {tally['놓침']}")
    print(f"괜찮은 레코드 중 경고한 것: 헛경보 {tally['헛경보']}, 정상 통과 {tally['정상 통과']}")


if __name__ == "__main__":
    main()
