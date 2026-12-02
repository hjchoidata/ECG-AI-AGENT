"""
ECG 맛보기 스크립트: 레코드 1개 → 읽기 → 50Hz 잡음 제거 → R-peak → 심박수 요약

사용법:
    python ecg_quick.py <레코드 경로(확장자 없이)> [초]
예:
    python ecg_quick.py C:\\Users\\<you>\\ecg-lab\\data\\x0014 60

출력은 요약 숫자만 (JSON). 신호 값이나 R-peak 위치 목록은 출력하지 않는다.
"""
import json
import sys

import numpy as np
import wfdb
import neurokit2 as nk
from scipy.signal import iirnotch, filtfilt


def pick_lead(names):
    """II 유도가 있으면 II, 없으면 첫 번째 채널."""
    for want in ("II", "ii", "MLII"):
        if want in names:
            return want
    return names[0]


def main():
    if len(sys.argv) < 2:
        print("usage: python ecg_quick.py <record_path_without_ext> [seconds]")
        sys.exit(1)

    rec_path = sys.argv[1]
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0

    # 1. 읽기: 설명서(.hea)를 먼저 보고, 필요한 구간만 신호(.dat)에서 읽기
    header = wfdb.rdheader(rec_path)
    fs = float(header.fs)
    lead = pick_lead(header.sig_name)
    n = min(int(seconds * fs), header.sig_len)
    rec = wfdb.rdrecord(rec_path, sampto=n, channel_names=[lead])
    sig = rec.p_signal[:, 0].astype(float)
    sig = np.nan_to_num(sig, nan=float(np.nanmedian(sig)))

    # 2. 필터: 50Hz 전원 잡음 제거(notch) + neurokit 기본 정리(기저선 흔들림 등)
    if fs > 120:
        b, a = iirnotch(w0=50.0, Q=30.0, fs=fs)
        sig = filtfilt(b, a, sig)
    cleaned = nk.ecg_clean(sig, sampling_rate=fs)

    # 3. R-peak 찾기
    _, info = nk.ecg_peaks(cleaned, sampling_rate=fs)
    peaks = np.asarray(info["ECG_R_Peaks"])

    # 4. 심박수 요약 (숫자만)
    result = {
        "sampling_rate_hz": fs,
        "lead_used": lead,
        "leads_available": len(header.sig_name),
        "total_duration_sec": round(header.sig_len / fs, 1),
        "analyzed_sec": round(n / fs, 1),
        "r_peaks_found": int(len(peaks)),
    }
    if len(peaks) >= 3:
        rr = np.diff(peaks) / fs
        hr = 60.0 / rr
        result.update({
            "heart_rate_mean_bpm": round(float(np.mean(hr)), 1),
            "heart_rate_min_bpm": round(float(np.min(hr)), 1),
            "heart_rate_max_bpm": round(float(np.max(hr)), 1),
            "rr_std_ms": round(float(np.std(rr) * 1000), 1),
        })
    else:
        result["note"] = "R-peak too few to compute heart rate"

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
