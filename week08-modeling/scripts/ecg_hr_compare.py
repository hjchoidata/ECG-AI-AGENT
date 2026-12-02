"""
심박수 두 가지 방법 비교 (8주차)

10초 창마다 세 가지 심박수를 구해 비교한다.
  ref  : .atr 정답 박동 (RR 중앙값)          ← 채점용, 실제 사용 땐 없음
  peak : 우리 R-peak (neurokit, 0.2초)
  acf  : 자기상관으로 잰 주기 (ecg_spectral.py)

그리고 "두 방법이 서로 안 맞으면 경고"하는 교차 확인이
실제로 나쁜 레코드를 잡는지 채점한다.

기준값은 데이터를 보기 전에 정했다 (데이터 보고 맞추지 않기 위해):
  - acf 를 믿는 조건: 뚜렷함 >= 0.5
  - 불일치: |peak - acf| / acf > 15%
  - 레코드 경고: 비교 가능한 창 중 불일치 창이 20% 넘으면

사용법:
    python ecg_hr_compare.py               # 앞 60초 (창 6개)
    python ecg_hr_compare.py --seconds 0   # 전체 길이
"""
import argparse
import sys
from types import SimpleNamespace

import numpy as np

import ecg_pipeline as P
import ecg_spectral as S

WIN = 10.0
CLARITY_MIN = 0.5
DISAGREE = 0.15
FLAG_RATIO = 0.20
BAD_SENS = 0.90


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    import wfdb

    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    args = ap.parse_args()
    seconds = args.seconds if args.seconds > 0 else 1e9

    records = sorted(p.stem for p in P.DATA_DIR.glob("*.hea"))
    print("record 그룹  창  |  peak오차 acf오차(bpm, 정답 대비 중앙값)  acf뚜렷  불일치창  경고  |  정답민감도  판정")
    err = {"소아": {"peak": [], "acf": []}, "성인": {"peak": [], "acf": []}}
    tally = {"잘 잡음": 0, "놓침": 0, "헛경보": 0, "정상 통과": 0}

    for rec in records:
        grp = "성인" if rec.startswith("x1") else "소아"
        work = P.check_record(rec)
        opt = SimpleNamespace(seconds=seconds, min_rr=0.2, method="neurokit")
        try:
            P.step_load(rec, work, opt)
            P.step_filter(rec, work, opt)
            P.step_rpeak(rec, work, opt)
            chk = P.step_rpeak_check(rec, work, opt)
        except Exception as e:
            print(f"{rec:6s} ERROR {type(e).__name__}")
            continue

        filt = np.load(work / "filtered.npz")
        sig, fs = filt["signal"], float(filt["fs"])
        peaks = np.sort(np.load(work / "rpeaks.npz")["peaks"])
        n = len(sig)

        ann = wfdb.rdann(str(P.DATA_DIR / rec), "atr", sampto=n)
        ref_beats = np.sort(np.array([s for s, sym in zip(ann.sample, ann.symbol)
                                      if sym not in P.NON_BEAT_SYMBOLS]))

        acf = S.acf_hr(sig, fs, WIN)
        pk = S.rpeak_hr_windows(peaks, fs, n, WIN)
        ref = S.rpeak_hr_windows(ref_beats, fs, n, WIN) if len(ref_beats) else [(0, None, 0)] * len(acf)

        pe, ae, clar, dis, comp = [], [], [], 0, 0
        for (t, a_bpm, c), (_, p_bpm, _), (_, r_bpm, _) in zip(acf, pk, ref):
            clar.append(c)
            if r_bpm:
                if p_bpm:
                    pe.append(abs(p_bpm - r_bpm))
                if a_bpm and c >= CLARITY_MIN:
                    ae.append(abs(a_bpm - r_bpm))
            # 교차 확인 (정답 없이 계산)
            if a_bpm and c >= CLARITY_MIN:
                comp += 1
                if p_bpm is None or abs(p_bpm - a_bpm) / a_bpm > DISAGREE:
                    dis += 1
        flagged = comp > 0 and dis / comp > FLAG_RATIO
        err[grp]["peak"] += pe
        err[grp]["acf"] += ae

        med = lambda v: f"{np.median(v):7.1f}" if v else "      -"
        sens = chk.get("sensitivity") if chk.get("checked") else None
        if sens is None:
            verdict = "정답없음"
        else:
            bad = sens < BAD_SENS
            verdict = ("잘 잡음" if flagged and bad else "놓침" if bad else
                       "헛경보" if flagged else "정상 통과")
            tally[verdict] += 1
        print(f"{rec:6s} {grp}  {len(acf):3d}  |  {med(pe)}  {med(ae)}"
              f"                     {np.median(clar):5.2f}   {dis:2d}/{comp:<2d}   {'경고' if flagged else '  - '}  |  "
              f"{'   -' if sens is None else f'{sens:7.3f}'}  {verdict}")

    print("\n=== 정답 대비 오차 (10초 창, bpm) ===")
    for grp in ("소아", "성인"):
        for m in ("peak", "acf"):
            v = np.array(err[grp][m])
            if len(v):
                print(f"  {grp} {m:4s}: 중앙값 {np.median(v):5.1f}  90% {np.percentile(v, 90):6.1f}  "
                      f"10bpm 넘게 틀린 창 {np.mean(v > 10):.0%}  (창 {len(v)}개)")
    print("\n=== 교차 확인 경고 채점 (민감도 < 0.9 를 '실제로 나쁨'으로) ===")
    print(f"  실제로 나쁜 레코드: 잘 잡음 {tally['잘 잡음']}, 놓침 {tally['놓침']}")
    print(f"  괜찮은 레코드: 헛경보 {tally['헛경보']}, 정상 통과 {tally['정상 통과']}")


if __name__ == "__main__":
    main()
