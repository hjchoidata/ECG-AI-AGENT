"""
전 레코드 R-peak 방법 비교 (7주차)

data/ 폴더의 모든 레코드에 대해 load -> filter -> rpeak -> rpeak_check 를
여러 R-peak 방법으로 돌리고 .atr 정답과 비교한다.

사용법:
    python ecg_batch.py --seconds 60            # 앞 60초 (빠름)
    python ecg_batch.py                         # 레코드 전체 길이
    python ecg_batch.py --seconds 60 --only x1  # 이름이 x1 로 시작하는 레코드만 (성인)

결과:
    work/batch_rpeak.csv   레코드 x 방법별 결과 (로컬 전용)
    화면                   레코드별 민감도 + 방법별 요약 (소아/성인 따로)
"""
import argparse
import csv
import sys
import time
from types import SimpleNamespace

import numpy as np

import ecg_pipeline as P

# (이름, neurokit2 method, 최소 간격)
CONFIGS = [
    ("nk0.3", "neurokit", 0.3),
    ("nk0.2", "neurokit", 0.2),
    ("pantompkins", "pantompkins1985", 0.2),
    ("hamilton", "hamilton2002", 0.2),
    ("elgendi", "elgendi2010", 0.2),
    ("engzee", "engzeemod2012", 0.2),
]


def group_of(record):
    # 레코드 이름 규칙: x001~x0029 소아, x100~ 성인 (데이터셋 파일 이름 기준)
    return "성인" if record.startswith("x1") else "소아"


def clean_msg(e):
    msg = f"{type(e).__name__}: {e}"
    for base in (str(P.HERE), P.HERE.as_posix()):
        msg = msg.replace(base, "<lab>")
    return msg[:120]


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=1e9)
    ap.add_argument("--only", default="")
    args = ap.parse_args()

    records = sorted(p.stem for p in P.DATA_DIR.glob("*.hea") if p.stem.startswith(args.only))
    if not records:
        print("data 폴더에 레코드가 없음")
        sys.exit(1)

    names = [c[0] for c in CONFIGS]
    print("record   group  beats paced  " + "  ".join(f"{n:>11s}" for n in names) + "   (민감도)")
    rows = []
    t0 = time.time()
    for rec in records:
        work = P.check_record(rec)
        base = SimpleNamespace(seconds=args.seconds, min_rr=0.2, method="neurokit")
        try:
            P.step_load(rec, work, base)
            P.step_filter(rec, work, base)
        except Exception as e:
            print(f"{rec:8s} ERROR (load/filter) {clean_msg(e)}")
            continue

        cells = []
        for name, method, mr in CONFIGS:
            row = {"record": rec, "group": group_of(rec), "config": name}
            try:
                opt = SimpleNamespace(seconds=args.seconds, min_rr=mr, method=method)
                P.step_rpeak(rec, work, opt)
                chk = P.step_rpeak_check(rec, work, opt)
                if chk.get("checked"):
                    row.update(
                        ref_beats=chk["reference_beats"], paced=chk["paced_beats_in_window"],
                        found=chk["found_peaks"], sens=chk["sensitivity"], ppv=chk["positive_predictivity"],
                    )
                    cells.append(f"{chk['sensitivity']:11.3f}")
                else:
                    row["note"] = chk.get("reason", "")
                    cells.append(f"{'정답없음':>9s}")
            except Exception as e:
                row["error"] = clean_msg(e)
                cells.append(f"{'ERROR':>11s}")
            rows.append(row)

        first = next((r for r in rows if r["record"] == rec and "ref_beats" in r), {})
        print(f"{rec:8s} {group_of(rec):4s} {first.get('ref_beats', '-'):>6} {first.get('paced', '-'):>5}  "
              + "  ".join(cells))

    # 오류 메시지는 방법별로 한 번씩만
    seen = set()
    for r in rows:
        if "error" in r and r["config"] not in seen:
            seen.add(r["config"])
            print(f"[{r['config']} 오류 예시] {r['error']}")

    out = P.WORK_DIR / "batch_rpeak.csv"
    keys = ["record", "group", "config", "ref_beats", "paced", "found", "sens", "ppv", "note", "error"]
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)

    print("\n=== 요약 (평균 민감도 / 평균 양성예측도 / 0.99 미만 레코드 수) ===")
    for grp in ("소아", "성인"):
        print(f"[{grp}]")
        for name in names:
            ok = [r for r in rows if r["group"] == grp and r["config"] == name and "sens" in r]
            if not ok:
                continue
            s = np.array([r["sens"] for r in ok])
            p = np.array([r["ppv"] for r in ok])
            bad = int(np.sum(np.minimum(s, p) < 0.99))
            print(f"  {name:12s} 민감도 {s.mean():.3f}  양성예측도 {p.mean():.3f}  "
                  f"0.99 미만 {bad}/{len(ok)}")
    print(f"걸린 시간 {time.time() - t0:.0f}초, 저장: work/batch_rpeak.csv")


if __name__ == "__main__":
    main()
