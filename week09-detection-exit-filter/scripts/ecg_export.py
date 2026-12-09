"""
출구 필터 (9주차) — 이 컴퓨터 밖으로 나가도 되는 집계만 만든다

읽는 것:  work/*/detect.json  (ecg_detect.py 결과, 레코드별 사건 시각 = L1)
쓰는 것:  export/summary.json (L2 집계만)

규칙 (5주차 설계)
  1. 허용 목록: 정해둔 키만 내보낸다. 모르는 키가 하나라도 있으면 멈춘다
  2. 작은 칸 가리기: 1~4 인 개수는 "<5" 로 바꾼다 (소수 환자 특정 방지)
     시간당 비율은 내보내지 않는다 (전체 시간 x 비율로 가린 개수를 되살릴 수 있어서)
  3. 마지막 검사: 내보낼 글 전체에서 레코드 ID, 파일 경로, 시각 표기가 보이면
     지우고 보내는 게 아니라 **멈추고 아무것도 쓰지 않는다**
  4. 이 판단은 LLM 이 아니라 이 코드가 한다

사용법:
    python ecg_export.py
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
EXPORT = HERE / "export"
MIN_CELL = 5

ALLOWED_KEYS = {
    "records_included",
    "monitored_hours",
    "records_with_vt_alarm",
    "records_with_svt_alarm",
    "records_with_review",
    "records_without_alarm",
    "vt_alarms_total",
    "svt_alarms_total",
    "review_total",
    "note",
}
NOTE = ("Aggregate counts only. Record counts of 1-4 are shown as <5. "
        "Rhythm classification alarms only, not a clinical judgement or urgency.")

FORBIDDEN = [
    (re.compile(r"\bx\d{3,4}\b", re.I), "레코드 ID"),
    (re.compile(r"[A-Za-z]:[\\/]|\\\\|/(home|mnt|Users)/", re.I), "파일 경로"),
    (re.compile(r"start_sec|end_sec|\d+(\.\d+)?\s*s\s*~", re.I), "사건 시각"),
    (re.compile(r"subject_id|file_name|diagnosis", re.I), "환자 정보 필드"),
]


class Halt(Exception):
    pass


def small(n):
    return "<5" if 0 < n < MIN_CELL else n


def build():
    files = sorted(WORK.glob("*/detect.json"))
    if not files:
        raise Halt("detect.json 이 없음. 먼저 ecg_detect 로 레코드를 분석해야 함")
    det = [json.loads(p.read_text(encoding="utf-8")) for p in files]
    if len(det) < MIN_CELL:
        raise Halt(f"분석된 레코드가 {len(det)}개뿐이라 집계로도 개인이 드러날 수 있음 ({MIN_CELL}개 이상 필요)")
    hours = sum(d["monitored_min"] for d in det) / 60
    vt = sum(d["vt_alarm_count"] for d in det)
    svt = sum(d["svt_alarm_count"] for d in det)
    rev = sum(d["review_count"] for d in det)
    return {
        "records_included": len(det),
        "monitored_hours": round(hours, 1),
        "records_with_vt_alarm": small(sum(d["vt_alarm_count"] > 0 for d in det)),
        "records_with_svt_alarm": small(sum(d["svt_alarm_count"] > 0 for d in det)),
        "records_with_review": small(sum(d["review_count"] > 0 for d in det)),
        "records_without_alarm": small(sum(d["vt_alarm_count"] + d["svt_alarm_count"] == 0 for d in det)),
        # 시간당 비율은 내보내지 않는다: 전체 시간과 비율이 있으면 "<5" 로 가린 개수를 거꾸로 계산할 수 있다
        "vt_alarms_total": small(vt),
        "svt_alarms_total": small(svt),
        "review_total": small(rev),
        "note": NOTE,
    }


def check(summary):
    """출구 검사. 하나라도 걸리면 Halt."""
    extra = set(summary) - ALLOWED_KEYS
    if extra:
        raise Halt(f"허용 목록에 없는 항목: {sorted(extra)}")
    for k, v in summary.items():
        if k == "note":
            if v != NOTE:
                raise Halt("note 가 정해둔 문구와 다름")
            continue
        if not (isinstance(v, (int, float)) or v == "<5"):
            raise Halt(f"{k} 값이 숫자나 '<5' 가 아님")
    text = json.dumps(summary, ensure_ascii=False)
    for pat, what in FORBIDDEN:
        if pat.search(text):
            raise Halt(f"내보낼 내용에 {what} 형태가 보임")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        summary = build()
        check(summary)
        EXPORT.mkdir(exist_ok=True)
        (EXPORT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        out = {"ok": True, "records_included": summary["records_included"], "summary": summary}
    except Halt as e:
        out = {"ok": False, "error": str(e)}
    except Exception as e:
        out = {"ok": False, "error": f"{type(e).__name__} (상세 내용은 경로가 섞일 수 있어 생략)"}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
