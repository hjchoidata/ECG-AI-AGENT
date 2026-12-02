"""
주기로 재는 심박수 (8주차)

박동을 하나씩 세지 않고, 신호가 "몇 초마다 자기 자신과 닮는지"로 심박수를 잰다.
자기상관(autocorrelation): 신호를 조금씩 밀어가며 원래 신호와 겹쳐보고,
가장 잘 겹치는 밀림 거리 = 한 박동의 길이(주기)다.
음악에서 음 높이(pitch)를 찾을 때 쓰는 고전 기법과 같은 원리.

- 뾰족한 QRS든, 물결 같은 VT든 "반복된다"는 사실만 쓰므로 모양에 덜 민감하다.
- 배수 오류 방지: 가장 잘 겹치는 거리의 1/2, 1/3 지점도 거의 그만큼 잘 겹치면
  더 짧은 쪽(= 더 빠른 심박수)을 고른다. (두 박동마다 한 번으로 잘못 세는 걸 막음)

numpy/scipy만 쓴다 (neurokit2, wfdb 불필요).
"""
import numpy as np
from scipy.signal import decimate

HR_MIN_BPM = 42
HR_MAX_BPM = 300
TARGET_FS = 100.0      # 계산용으로 줄인 샘플링 주파수
SHORTER_RATIO = 0.8    # 짧은 주기 후보가 최고점의 이 비율 이상이면 짧은 쪽 선택


def _downsample(sig, fs):
    q = max(1, int(round(fs / TARGET_FS)))
    if q > 1:
        sig = decimate(sig, q, ftype="fir", zero_phase=True)
    return sig, fs / q


def _acf(x):
    x = x - x.mean()
    n = len(x)
    f = np.fft.rfft(x, 2 * n)
    a = np.fft.irfft(f * np.conj(f))[:n]
    return a / a[0] if a[0] > 0 else a


def _is_local_max(a, i):
    return 0 < i < len(a) - 1 and a[i] >= a[i - 1] and a[i] >= a[i + 1]


def acf_hr_window(sig, fs):
    """창 하나의 심박수(bpm)와 반복 뚜렷함(0~1, 자기상관 최고점 높이)."""
    x, xfs = _downsample(np.asarray(sig, float), fs)
    a = _acf(x)
    lo = int(xfs * 60.0 / HR_MAX_BPM)
    hi = min(len(a) - 2, int(xfs * 60.0 / HR_MIN_BPM))
    if hi <= lo + 2:
        return None, 0.0
    seg = a[lo:hi + 1]
    k = lo + int(np.argmax(seg))
    best = a[k]
    if best <= 0:
        return None, 0.0
    # 배수 오류 방지: k/2, k/3 근처에 거의 같은 높이의 봉우리가 있으면 그쪽
    for div in (3, 2):
        c = int(round(k / div))
        if c < lo:
            continue
        w = max(1, int(0.03 * xfs))
        j0, j1 = max(lo, c - w), min(hi, c + w)
        j = j0 + int(np.argmax(a[j0:j1 + 1]))
        if _is_local_max(a, j) and a[j] >= SHORTER_RATIO * best:
            k, best = j, a[j]
            break
    # 봉우리 위치를 포물선으로 다듬기 (샘플 사이 위치)
    if 0 < k < len(a) - 1:
        y0, y1, y2 = a[k - 1], a[k], a[k + 1]
        den = y0 - 2 * y1 + y2
        off = 0.5 * (y0 - y2) / den if den != 0 else 0.0
    else:
        off = 0.0
    period = (k + off) / xfs
    return 60.0 / period, float(best)


def acf_hr(sig, fs, win_sec=10.0):
    """창마다 (시작초, bpm, 뚜렷함) 목록."""
    n = int(win_sec * fs)
    out = []
    for start in range(0, len(sig) - n + 1, n):
        bpm, clar = acf_hr_window(sig[start:start + n], fs)
        out.append((start / fs, bpm, clar))
    return out


def rpeak_hr_windows(peaks, fs, total_len, win_sec=10.0):
    """같은 창 단위로 R-peak 기반 심박수 (RR 중앙값 기준)."""
    n = int(win_sec * fs)
    out = []
    for start in range(0, total_len - n + 1, n):
        sel = peaks[(peaks >= start) & (peaks < start + n)]
        if len(sel) >= 3:
            rr = np.median(np.diff(sel)) / fs
            out.append((start / fs, 60.0 / rr, len(sel)))
        else:
            out.append((start / fs, None, len(sel)))
    return out
