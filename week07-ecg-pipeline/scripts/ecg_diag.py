"""
R-peak 비교 진단 (7주차): 못 찾은 건가, 위치만 어긋난 건가?

사용법:
    python ecg_diag.py x109 x105 x100 x0014

레코드마다 (II 유도, neurokit 0.2초, 앞 60초)
    - 정답 박동 수 / 찾은 수
    - 허용 오차 0.05 / 0.15 / 0.30 / 0.50초 일 때 민감도·양성예측도
    - 정답 박동마다 가장 가까운 검출 박동까지 거리(ms): 중앙값, 90% 값
    - 그 거리의 부호: 검출이 정답보다 앞(-)인지 뒤(+)인지 중앙값
"""
import sys
from types import SimpleNamespace

import numpy as np

import ecg_pipeline as P


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    records = sys.argv[1:] or ["x109", "x105", "x100", "x0014"]
    import wfdb

    for rec in records:
        work = P.check_record(rec)
        opt = SimpleNamespace(seconds=60, min_rr=0.2, method="neurokit")
        P.step_load(rec, work, opt)
        P.step_filter(rec, work, opt)
        P.step_rpeak(rec, work, opt)
        d = np.load(work / "rpeaks.npz")
        peaks, fs = np.sort(d["peaks"]), float(d["fs"])
        n = int(np.load(work / "raw.npz")["n"])
        ann = wfdb.rdann(str(P.DATA_DIR / rec), "atr", sampto=n)
        ref = np.sort(np.array([s for s, sym in zip(ann.sample, ann.symbol)
                                if sym not in P.NON_BEAT_SYMBOLS]))

        print(f"\n[{rec}] 정답 박동 {len(ref)}개, 찾은 박동 {len(peaks)}개")
        for w in (0.05, 0.15, 0.30, 0.50):
            tp, fp, fn = P.match_peaks(ref, peaks, int(w * fs))
            print(f"  허용 오차 {w:.2f}초: 민감도 {tp / max(1, tp + fn):.3f}  양성예측도 {tp / max(1, tp + fp):.3f}")
        if len(peaks):
            idx = np.searchsorted(peaks, ref)
            cand = np.stack([peaks[np.clip(idx - 1, 0, len(peaks) - 1)], peaks[np.clip(idx, 0, len(peaks) - 1)]])
            diff = cand - ref
            nearest = diff[np.argmin(np.abs(diff), axis=0), np.arange(len(ref))]
            ms = nearest / fs * 1000
            print(f"  정답→가장 가까운 검출 거리: 중앙값 {np.median(np.abs(ms)):.0f}ms, "
                  f"90% {np.percentile(np.abs(ms), 90):.0f}ms, 부호 중앙값 {np.median(ms):+.0f}ms")


if __name__ == "__main__":
    main()
