"""
ECG 파이프라인 (7주차 v2): 나이 기준 라벨 + R-peak 정확도 검사

사용법:
    python ecg_pipeline.py <단계> --record <레코드 이름> [--seconds 60] [--min-rr 0.2] [--method neurokit]

단계:
    load         레코드 읽기 (앞 N초, II 유도) + 나이대 확인
    quality      신호 품질 확인 (빈 값, 평평한 구간, 진폭)
    filter       50Hz 전원 잡음 제거 + 기저선 정리
    rpeak        R-peak 찾기
    rpeak_check  찾은 R-peak 를 .atr 주석(전문가 확인 박동 위치)과 비교
    features     심박수·RR 간격 특징 + 나이대 기준 라벨
    all          위 단계를 순서대로 (중간에 실패하면 멈춤)

규칙:
    - 레코드는 이 스크립트 옆 data/ 폴더 안에서만 찾는다. 경로는 받지 않는다.
    - 중간 결과(신호, R-peak 위치)는 work/<레코드>/ 에 파일로 저장하고 출력하지 않는다.
    - 나이는 data/*-subject-info.csv 에서 읽고, 출력에는 "나이대"만 낸다.
    - 진단(diagnosis) 칸은 읽지 않는다. 8주차 예측의 정답이라 모델 대화에 들어가면 안 된다.
    - 출력은 항상 JSON 한 덩어리. 성공이면 "ok": true, 실패면 "ok": false + "error".
    - 실패하면 종료 코드 1.
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
WORK_DIR = HERE / "work"
SUBJECT_INFO_FILES = ["children-subject-info.csv", "adults-subject-info.csv"]

# ---------------------------------------------------------------
# 기준표 (여기서만 고치면 된다)
# ---------------------------------------------------------------
# 나이대별 정상 심박수 (bpm)
# 출처: Open RN, Nursing Skills (2021), Table 1.3b "Normal Heart Rate by Age"
# (나이 상한(년, 미만), 나이대 이름, 정상 하한, 정상 상한)
AGE_HR_TABLE = [
    (1 / 12, "신생아 (0~1개월)", 100, 160),
    (1, "영아 (1~12개월)", 80, 140),
    (3, "유아 (1~3세)", 80, 130),
    (6, "학령전 (3~5세)", 80, 110),
    (13, "학령기 (6~12세)", 70, 100),
    (float("inf"), "청소년·성인 (13세 이상)", 60, 100),
]

LABEL_RULES = {
    # RR 간격 변동계수 = RR 표준편차 / RR 평균 (임시 기준, 임상 기준 아님)
    "rr_regularity": [
        (0.05, "일정함"),
        (0.10, "약간 변동 있음 (불규칙 아님)"),
        (float("inf"), "불규칙"),
    ],
    # 품질
    "quality_max_nan_ratio": 0.01,
    "quality_max_flat_ratio": 0.05,   # 아래 길이 이상 일자인 구간이 전체의 5% 넘으면 나쁨
    "quality_flat_min_sec": 0.2,      # 이만큼 계속 같은 값이면 "평평한 구간"으로 본다
    "quality_min_amplitude_mv": 0.1,
    # R-peak 신뢰도 (정답 없이도 계산 가능한 자기 점검)
    # "빈 구간" = R-peak 사이 간격이 (중앙 간격 x gap_factor) 와 gap_min_sec 둘 다보다 긴 곳
    # 빈 구간이 분석 시간의 gap_max_ratio 를 넘으면 심박수를 믿을 수 없다고 본다
    # (7주차: 성인 VT 기록에서 박동을 몇 초씩 통째로 놓치는 걸 발견해서 추가)
    "gap_factor": 2.5,
    "gap_min_sec": 1.5,
    "gap_max_ratio": 0.10,
    # R-peak 정확도 (민감도·양성예측도 중 낮은 쪽 기준)
    "rpeak_accuracy": [
        (0.95, "낮음"),
        (0.99, "보통"),
        (float("inf"), "좋음"),
    ],
}

PEAK_RULES = {
    # R-peak 사이 최소 간격(초). neurokit2 기본값 0.3초 = 최대 200 bpm 까지만 셀 수 있음.
    # 7주차 전 레코드 비교(앞 60초, 39개): 0.3초 -> 0.2초로 바꾸니 소아 빈맥 레코드 민감도가 크게 오르고
    # (예: 0.63 -> 0.98) 양성예측도는 거의 그대로여서 0.2초로 정함. ("neurokit" 방법에만 적용)
    "min_rr_sec": 0.2,
    # R-peak 찾는 방법 (neurokit2 ecg_peaks 의 method)
    "method": "neurokit",
    # .atr 과 비교할 때 같은 박동으로 볼 허용 오차(초)
    "match_window_sec": 0.15,
}

# .atr 기호 중 "박동이 아닌 것" (리듬 변화 '+', 잡음 '~' 등). 나머지는 전부 박동으로 본다.
# 처음엔 표준 박동 기호만 박동으로 셌는데, 이 데이터셋은 빈맥 박동을 'X'(aux "AVNRT")로 적어서
# 박동 171개 중 50개만 정답으로 잡혔다 → "박동 아닌 기호"를 빼는 방식으로 바꿈.
NON_BEAT_SYMBOLS = set("+~|\"[]!x()ptu`'^=sT*D@")
# 인공 자극(pacing) 박동: 전기생리검사 중 카테터로 자극한 박동 (aux "/A" 심방, "/V" 심실)
PACED_SYMBOLS = {"/"}


def label(value, rules):
    for upper, name in rules:
        if value < upper:
            return name
    return rules[-1][1]


def flat_segment_ratio(sig, fs, min_sec):
    """같은 값이 min_sec 이상 계속되는 구간이 전체에서 차지하는 비율.
    (옆 칸끼리 우연히 같은 값은 고해상도 신호에서 흔하므로 세지 않는다)"""
    same = np.abs(np.diff(sig)) < 1e-6
    min_len = max(1, int(min_sec * fs))
    flat_samples = 0
    run = 0
    for s in same:
        if s:
            run += 1
        else:
            if run >= min_len:
                flat_samples += run
            run = 0
    if run >= min_len:
        flat_samples += run
    return flat_samples / max(1, len(sig))


def parse_age(text):
    """'13.6' -> 13.6, '.14.3' 같은 잘못 적힌 값도 숫자만 골라서 시도. 실패하면 None."""
    m = re.search(r"\d+(?:\.\d+)?", str(text or ""))
    return float(m.group()) if m else None


def lookup_age(record):
    """subject-info CSV 에서 나이만 읽는다. 진단 칸은 건드리지 않는다."""
    for fname in SUBJECT_INFO_FILES:
        path = DATA_DIR / fname
        if not path.exists():
            continue
        with open(path, newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if (row.get("file_name") or "").strip() == record:
                    return parse_age(row.get("age")), fname
    return None, None


def age_group(age):
    if age is None:
        return None
    for upper, name, lo, hi in AGE_HR_TABLE:
        if age < upper:
            return name, lo, hi
    return AGE_HR_TABLE[-1][1:]


def match_peaks(ref, test, window):
    """ref(정답)와 test(찾은 것)를 허용 오차 안에서 1:1 로 짝짓는다."""
    ref = np.sort(np.asarray(ref))
    test = np.sort(np.asarray(test))
    used = np.zeros(len(test), dtype=bool)
    tp = 0
    j = 0
    for r in ref:
        while j < len(test) and test[j] < r - window:
            j += 1
        k = j
        best = -1
        while k < len(test) and test[k] <= r + window:
            if not used[k] and (best < 0 or abs(test[k] - r) < abs(test[best] - r)):
                best = k
            k += 1
        if best >= 0:
            used[best] = True
            tp += 1
    fn = len(ref) - tp
    fp = len(test) - tp
    return tp, fp, fn


# ---------------------------------------------------------------
# 공통
# ---------------------------------------------------------------
class StepError(Exception):
    def __init__(self, message, hint=""):
        super().__init__(message)
        self.hint = hint


def check_record(record):
    """레코드 이름만 받는다. 경로·이상한 글자는 거부."""
    if not re.fullmatch(r"[A-Za-z0-9_]{1,32}", record):
        raise StepError(
            f"invalid record name: {record}",
            "use only the record name like x0014, not a path",
        )
    if not (DATA_DIR / f"{record}.hea").exists():
        raise StepError(
            f"record not found: {record}",
            "check the record name; only records in the data folder can be used",
        )
    work = WORK_DIR / record
    work.mkdir(parents=True, exist_ok=True)
    return work


def need(work, name, step_to_run):
    path = work / name
    if not path.exists():
        raise StepError(
            f"missing input from previous step: {name}",
            f"run the '{step_to_run}' step first",
        )
    return np.load(path)


# ---------------------------------------------------------------
# 단계
# ---------------------------------------------------------------
def step_load(record, work, opt):
    import wfdb

    rec_path = str(DATA_DIR / record)
    header = wfdb.rdheader(rec_path)
    fs = float(header.fs)
    names = list(header.sig_name)
    want = getattr(opt, "lead", None)
    if want:
        if want not in names:
            raise StepError(f"lead not found: {want}", "available leads: " + ", ".join(names[:12]))
        lead = want
    else:
        lead = next((n for n in ("II", "ii", "MLII") if n in names), names[0])
    n = min(int(opt.seconds * fs), header.sig_len)
    rec = wfdb.rdrecord(rec_path, sampto=n, channel_names=[lead])
    sig = rec.p_signal[:, 0].astype(float)

    age, _src = lookup_age(record)
    np.savez(work / "raw.npz", signal=sig, fs=fs, n=n, age=np.nan if age is None else age)

    group = age_group(age)
    return {
        "sampling_rate_hz": fs,
        "lead_used": lead,
        "leads_available": len(names),
        "total_duration_sec": round(header.sig_len / fs, 1),
        "analyzed_sec": round(n / fs, 1),
        "age_group": group[0] if group else "나이 정보 없음 (성인 기준 사용)",
    }


def step_quality(record, work, opt):
    d = need(work, "raw.npz", "load")
    sig, fs = d["signal"], float(d["fs"])
    nan_ratio = float(np.mean(np.isnan(sig)))
    clean = sig[~np.isnan(sig)]
    if clean.size < fs * 5:
        raise StepError("less than 5 seconds of valid signal", "this record cannot be analyzed")
    flat_ratio = flat_segment_ratio(clean, fs, LABEL_RULES["quality_flat_min_sec"])
    amp = float(np.percentile(clean, 99) - np.percentile(clean, 1))

    problems = []
    if nan_ratio > LABEL_RULES["quality_max_nan_ratio"]:
        problems.append("빈 값이 많음")
    if flat_ratio > LABEL_RULES["quality_max_flat_ratio"]:
        problems.append("평평한 구간이 많음")
    if amp < LABEL_RULES["quality_min_amplitude_mv"]:
        problems.append("진폭이 너무 작음")

    return {
        "nan_ratio": round(nan_ratio, 4),
        "flat_ratio": round(flat_ratio, 4),
        "amplitude_mv": round(amp, 3),
        "quality_label": "나쁨" if problems else "좋음",
        "quality_problems": problems,
        "quality_note": "빈 값·평평한 구간·진폭만 보는 간단한 신호 검사이며 의료 기준이 아님",
    }


def step_filter(record, work, opt):
    import neurokit2 as nk

    d = need(work, "raw.npz", "load")
    sig, fs = d["signal"], float(d["fs"])
    sig = np.nan_to_num(sig, nan=float(np.nanmedian(sig)))
    # neurokit2 ecg_clean 기본: 0.5Hz 고역통과(Butterworth 5차) + 전원 잡음 50Hz 제거
    # (예전에는 50Hz 노치를 따로 한 번 더 걸었는데, 겹쳐서 뺐다)
    cleaned = nk.ecg_clean(sig, sampling_rate=fs, method="neurokit", powerline=50)
    np.savez(work / "filtered.npz", signal=cleaned, fs=fs)
    return {"highpass_hz": 0.5, "powerline_hz": 50, "method": "neurokit2 ecg_clean"}


def step_rpeak(record, work, opt):
    import neurokit2 as nk

    d = need(work, "filtered.npz", "filter")
    sig, fs = d["signal"], float(d["fs"])
    method = getattr(opt, "method", PEAK_RULES["method"])
    kwargs = {"mindelay": opt.min_rr} if method == "neurokit" else {}  # mindelay 는 neurokit 방법 전용
    _, info = nk.ecg_peaks(sig, sampling_rate=fs, method=method, **kwargs)
    peaks = np.asarray(info["ECG_R_Peaks"], dtype=int)
    np.savez(work / "rpeaks.npz", peaks=peaks, fs=fs, min_rr=opt.min_rr)  # L1: 파일에만 저장
    if len(peaks) < 3:
        raise StepError(f"only {len(peaks)} R-peaks found", "signal may be too noisy or too short")
    return {
        "r_peaks_found": int(len(peaks)),
        "method": method,
        "min_rr_sec": opt.min_rr if method == "neurokit" else None,
        "max_countable_bpm": round(60.0 / opt.min_rr) if method == "neurokit" else None,
        "saved_to_file": True,
    }


def step_rpeak_check(record, work, opt):
    import wfdb

    d = need(work, "rpeaks.npz", "rpeak")
    peaks, fs = d["peaks"], float(d["fs"])
    raw = need(work, "raw.npz", "load")
    n = int(raw["n"])

    if not (DATA_DIR / f"{record}.atr").exists():
        return {"checked": False, "reason": ".atr 주석 파일 없음"}

    ann = wfdb.rdann(str(DATA_DIR / record), "atr", sampto=n)
    beats = [(s, sym) for s, sym in zip(ann.sample, ann.symbol) if sym not in NON_BEAT_SYMBOLS]
    ref = np.array([s for s, _ in beats])
    paced = sum(1 for _, sym in beats if sym in PACED_SYMBOLS)
    if len(ref) == 0:
        return {"checked": False, "reason": "분석 구간에 박동 주석이 없음"}

    window = int(PEAK_RULES["match_window_sec"] * fs)
    tp, fp, fn = match_peaks(ref, peaks, window)
    sens = tp / max(1, tp + fn)   # 정답 박동 중 찾은 비율
    ppv = tp / max(1, tp + fp)    # 찾은 것 중 진짜 박동 비율
    return {
        "checked": True,
        "reference_beats": int(len(ref)),
        "found_peaks": int(len(peaks)),
        "matched": int(tp),
        "missed": int(fn),
        "extra": int(fp),
        "sensitivity": round(sens, 4),
        "positive_predictivity": round(ppv, 4),
        "rpeak_accuracy_label": label(min(sens, ppv), LABEL_RULES["rpeak_accuracy"]),
        "paced_beats_in_window": int(paced),
        "pacing_note": (
            f"분석 구간 박동 {len(ref)}개 중 {paced}개는 카테터 인공 자극(pacing) 박동. "
            "심박수 특징에 자극 박동이 섞여 있음"
        ) if paced else "분석 구간에 인공 자극 박동 없음",
        "reference_note": ".atr 은 전문가가 구간을 정하고 알고리즘이 채운 뒤 다른 전문가가 확인한 박동 위치",
    }


def step_features(record, work, opt):
    d = need(work, "rpeaks.npz", "rpeak")
    peaks, fs = d["peaks"], float(d["fs"])
    raw = need(work, "raw.npz", "load")
    age = float(raw["age"])
    age = None if np.isnan(age) else age

    if len(peaks) < 3:
        raise StepError("not enough R-peaks for features", "run 'rpeak' again or check quality")
    rr = np.diff(peaks) / fs
    hr = 60.0 / rr
    rr_cv = float(np.std(rr) / np.mean(rr))
    hr_mean = float(np.mean(hr))

    # --- 자기 점검: R-peak 가 몇 초씩 통째로 비어 있으면 심박수를 내지 않는다 ---
    analyzed = int(raw["n"]) / fs
    gap_limit = max(LABEL_RULES["gap_min_sec"], LABEL_RULES["gap_factor"] * float(np.median(rr)))
    # 첫 박동 전, 마지막 박동 후 구간도 빈 구간 후보로 본다
    spans = np.concatenate([[peaks[0] / fs], rr, [analyzed - peaks[-1] / fs]])
    gaps = spans[spans > gap_limit]
    gap_ratio = float(gaps.sum() / max(analyzed, 1e-9))
    reliable = gap_ratio <= LABEL_RULES["gap_max_ratio"]
    check = {
        "rpeak_reliability": "높음" if reliable else "낮음",
        "longest_gap_sec": round(float(spans.max()), 2),
        "gap_time_ratio": round(gap_ratio, 3),
    }
    if not reliable:
        return {
            **check,
            "heart_rate_mean_bpm": None,
            "heart_rate_min_bpm": None,
            "heart_rate_max_bpm": None,
            "rr_std_ms": None,
            "rr_cv": None,
            "labels": {
                "heart_rate": "판단 불가 (R-peak 검출 신뢰 낮음)",
                "rr_regularity": "판단 불가 (R-peak 검출 신뢰 낮음)",
            },
            "warning": (
                f"분석 시간의 {gap_ratio:.0%} 동안 R-peak 를 찾지 못한 빈 구간이 있어 "
                "심박수를 계산하지 않음. 박동이 실제로 없었던 게 아니라 검출기가 놓쳤을 수 있음 "
                "(예: 넓은 QRS 빈맥)"
            ),
            "label_note": "라벨은 코드 기준표로 정한 것이며 임상 진단이 아님",
        }

    group = age_group(age) or AGE_HR_TABLE[-1][1:]
    name, lo, hi = group
    if hr_mean < lo:
        hr_word = "느림"
    elif hr_mean > hi:
        hr_word = "빠름"
    else:
        hr_word = "보통"
    basis = f"{name} 정상 {lo}–{hi} bpm 기준" + ("" if age is not None else ", 나이 정보 없음")

    return {
        **check,
        "heart_rate_mean_bpm": round(hr_mean, 1),
        "heart_rate_min_bpm": round(float(np.min(hr)), 1),
        "heart_rate_max_bpm": round(float(np.max(hr)), 1),
        "rr_std_ms": round(float(np.std(rr) * 1000), 1),
        "rr_cv": round(rr_cv, 3),
        "labels": {
            "heart_rate": f"{hr_word} ({basis})",
            "rr_regularity": label(rr_cv, LABEL_RULES["rr_regularity"]),
        },
        "label_note": "라벨은 코드 기준표로 정한 것이며 임상 진단이 아님",
    }


STEPS = {
    "load": step_load,
    "quality": step_quality,
    "filter": step_filter,
    "rpeak": step_rpeak,
    "rpeak_check": step_rpeak_check,
    "features": step_features,
}


# ---------------------------------------------------------------
# 실행
# ---------------------------------------------------------------
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    p = argparse.ArgumentParser()
    p.add_argument("step", choices=list(STEPS) + ["all"])
    p.add_argument("--record", required=True)
    p.add_argument("--seconds", type=float, default=60.0)
    p.add_argument("--min-rr", dest="min_rr", type=float, default=PEAK_RULES["min_rr_sec"])
    p.add_argument("--method", default=PEAK_RULES["method"])
    args = p.parse_args()

    out = {"ok": True, "step": args.step, "record": args.record}
    current = args.step
    try:
        work = check_record(args.record)
        if args.step == "all":
            out["results"] = {}
            for name, fn in STEPS.items():
                current = name
                out["results"][name] = fn(args.record, work, args)
        else:
            out["result"] = STEPS[args.step](args.record, work, args)
    except StepError as e:
        out = {"ok": False, "step": current, "record": args.record,
               "error": str(e), "hint": e.hint}
    except Exception as e:  # 예상 못 한 실패도 숨기지 않는다 (단, 경로는 가린다)
        msg = f"{type(e).__name__}: {e}"
        for base in (str(HERE), HERE.as_posix()):
            msg = msg.replace(base, "<lab>")
        out = {"ok": False, "step": current, "record": args.record,
               "error": msg, "hint": "unexpected error"}

    print(json.dumps(out, indent=2, ensure_ascii=False))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
