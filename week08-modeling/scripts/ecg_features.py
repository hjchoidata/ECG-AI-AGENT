"""
세그먼트별 특징 만들기 (8주차)

work/segments.csv 의 10초 조각마다 숫자 특징을 뽑아 work/features.csv 로 저장한다.
TabPFN 같은 표 데이터 모델이 바로 먹을 수 있는 "한 줄 = 한 조각" 표.

특징 (모두 정답지 없이 신호만으로 계산)
  II 유도
    hr_median        RR 중앙값으로 잰 심박수 (평균은 놓친 박동 하나에 크게 흔들려서 안 씀)
    rr_mad_ratio     RR 흔들림 (중앙절대편차 / 중앙값)
    n_peaks          찾은 R-peak 수
    gap_ratio        R-peak 빈 구간 비율 (7주차 자기 점검)
    acf_hr           자기상관으로 잰 심박수 (8주차)
    acf_clarity      그 값의 뚜렷함 (0~1)
    qrs_width_ms     QRS 폭 추정 (R-peak 주변이 꼭대기 높이의 절반 이상인 시간, 중앙값)
    amp_mv           진폭 (99% - 1%)
    skew             파형 비대칭도
    p_low/p_mid/p_high  대역별 에너지 비율 (0.5-3Hz / 3-10Hz / 10-40Hz)
  V1 유도
    v1_amp_mv, v1_skew, v1_qrs_width_ms

일부러 넣지 않은 것
  나이: SVT는 전부 소아, VT는 거의 전부 성인이라, 나이를 넣으면 모델이 "어른이냐"만 보고 맞힌다.
  레코드 이름, 시작 위치: 같은 사람 구별용 정보라 누수.

사용법:
    python ecg_features.py
"""
import csv
import sys

import numpy as np
from scipy.signal import welch
from scipy.stats import skew

import ecg_pipeline as P
import ecg_spectral as S

MIN_RR = 0.2


def read_lead(record, lead):
    import wfdb

    hdr = wfdb.rdheader(str(P.DATA_DIR / record))
    if lead not in hdr.sig_name:
        return None, float(hdr.fs)
    rec = wfdb.rdrecord(str(P.DATA_DIR / record), channel_names=[lead])
    sig = rec.p_signal[:, 0].astype(float)
    return np.nan_to_num(sig, nan=float(np.nanmedian(sig))), float(hdr.fs)


def clean_and_peaks(sig, fs):
    import neurokit2 as nk

    cleaned = nk.ecg_clean(sig, sampling_rate=fs, method="neurokit", powerline=50)
    _, info = nk.ecg_peaks(cleaned, sampling_rate=fs, mindelay=MIN_RR)
    return cleaned, np.sort(np.asarray(info["ECG_R_Peaks"], dtype=int))


def qrs_width_ms(x, peaks, fs):
    """꼭대기 높이의 절반 이상으로 머무는 시간 (아주 거친 QRS 폭 추정)."""
    w = int(0.15 * fs)
    widths = []
    for p in peaks:
        a, b = max(0, p - w), min(len(x), p + w)
        seg = x[a:b] - np.median(x[a:b])
        k = p - a
        if k <= 0 or k >= len(seg):
            continue
        h = seg[k]
        if abs(h) < 1e-6:
            continue
        above = np.abs(seg) >= 0.5 * abs(h)
        l = k
        while l > 0 and above[l - 1]:
            l -= 1
        r = k
        while r < len(seg) - 1 and above[r + 1]:
            r += 1
        widths.append((r - l + 1) / fs * 1000)
    return float(np.median(widths)) if widths else np.nan


def band_ratios(x, fs):
    f, p = welch(x, fs=fs, nperseg=min(len(x), int(fs * 4)))
    tot = p[(f >= 0.5) & (f <= 40)].sum()
    if tot <= 0:
        return np.nan, np.nan, np.nan
    r = lambda lo, hi: float(p[(f >= lo) & (f < hi)].sum() / tot)
    return r(0.5, 3), r(3, 10), r(10, 40)


def features_for(x, peaks, fs, start, end):
    seg = x[start:end]
    pk = peaks[(peaks >= start) & (peaks < end)] - start
    out = {}
    if len(pk) >= 3:
        rr = np.diff(pk) / fs
        med = float(np.median(rr))
        out["hr_median"] = 60.0 / med
        out["rr_mad_ratio"] = float(np.median(np.abs(rr - med)) / med)
    else:
        out["hr_median"] = np.nan
        out["rr_mad_ratio"] = np.nan
    out["n_peaks"] = len(pk)
    dur = (end - start) / fs
    if len(pk) >= 2:
        spans = np.concatenate([[pk[0] / fs], np.diff(pk) / fs, [dur - pk[-1] / fs]])
        limit = max(1.5, 2.5 * float(np.median(np.diff(pk) / fs)))
        out["gap_ratio"] = float(spans[spans > limit].sum() / dur)
    else:
        out["gap_ratio"] = 1.0
    a_hr, clar = S.acf_hr_window(seg, fs)
    out["acf_hr"] = a_hr if a_hr else np.nan
    out["acf_clarity"] = clar
    out["qrs_width_ms"] = qrs_width_ms(seg, pk, fs)
    out["amp_mv"] = float(np.percentile(seg, 99) - np.percentile(seg, 1))
    out["skew"] = float(skew(seg))
    out["p_low"], out["p_mid"], out["p_high"] = band_ratios(seg, fs)
    return out


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    seg_path = P.WORK_DIR / "segments.csv"
    if not seg_path.exists():
        print("ERROR: work/segments.csv 가 없음. 먼저 python ecg_make_segments.py")
        sys.exit(1)
    with open(seg_path, encoding="utf-8") as f:
        segs = list(csv.DictReader(f))

    by_rec = {}
    for s in segs:
        by_rec.setdefault(s["record"], []).append(s)

    rows = []
    for i, (rec, items) in enumerate(sorted(by_rec.items()), 1):
        print(f"[{i}/{len(by_rec)}] {rec} 조각 {len(items)}개", flush=True)
        ii, fs = read_lead(rec, "II")
        x2, pk2 = clean_and_peaks(ii, fs)
        v1, _ = read_lead(rec, "V1")
        if v1 is not None:
            x1, pk1 = clean_and_peaks(v1, fs)
        for s in items:
            a, b = int(s["start_sample"]), int(s["end_sample"])
            feat = features_for(x2, pk2, fs, a, b)
            if v1 is not None:
                seg1 = x1[a:b]
                pk1s = pk1[(pk1 >= a) & (pk1 < b)] - a
                feat["v1_amp_mv"] = float(np.percentile(seg1, 99) - np.percentile(seg1, 1))
                feat["v1_skew"] = float(skew(seg1))
                feat["v1_qrs_width_ms"] = qrs_width_ms(seg1, pk1s, fs)
            else:
                feat["v1_amp_mv"] = feat["v1_skew"] = feat["v1_qrs_width_ms"] = np.nan
            rows.append({
                "record": rec,
                "group": "adult" if rec.startswith("x1") else "child",
                "label": s["label"],
                "split": s["split"],
                **{k: (round(v, 5) if isinstance(v, float) and not np.isnan(v) else v) for k, v in feat.items()},
            })

    out = P.WORK_DIR / "features.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # 라벨별 특징 중앙값 (집계만)
    print("\n=== 라벨별 특징 중앙값 ===")
    keys = ["hr_median", "acf_hr", "acf_clarity", "qrs_width_ms", "rr_mad_ratio", "gap_ratio", "v1_qrs_width_ms"]
    print(f"{'':10s}" + "".join(f"{k:>16s}" for k in keys))
    for lab in ("NON_TACHY", "SVT", "VT"):
        g = [r for r in rows if r["label"] == lab]
        vals = []
        for k in keys:
            v = np.array([r[k] for r in g], dtype=float)
            vals.append(np.nanmedian(v) if np.any(~np.isnan(v)) else np.nan)
        print(f"{lab:10s}" + "".join(f"{v:16.3f}" for v in vals))
    print(f"\n저장: work/features.csv ({len(rows)}줄)")


if __name__ == "__main__":
    main()
