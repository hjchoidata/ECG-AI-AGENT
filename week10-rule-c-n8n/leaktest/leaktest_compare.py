"""
누출 시험: 일부러 망가뜨린 JSON 파일들을 ecg_export.py 의 check() 에 하나씩 넣어 판정을 본다.

- 파일을 고치거나 export/summary.json 을 쓰지 않는다. 읽고 판정만 한다.
- 같은 파일을 n8n 재검사 노드에도 넣어서, 두 판정이 같은지 비교한다.

사용법: 레포에서 바로 실행할 수 있다 (파이썬 표준 라이브러리만 사용)
    python leaktest_compare.py
ecg-lab 폴더에 둘 때는 시험 파일을 export/_leaktest/ 에 넣는다.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))  # 레포 배치
sys.path.insert(0, str(HERE))                      # ecg-lab 배치 (같은 폴더가 우선)
from ecg_export import Halt, check  # noqa: E402

TEST_DIR = HERE / "export" / "_leaktest"
if not TEST_DIR.exists():
    TEST_DIR = HERE / "cases"

# n8n 쪽 기대 판정 (n8n 에만 있는 [추가] 검사 때문에 다를 수 있는 곳 표시)
N8N_EXPECTED = {
    "00_good": "pass",
    "01_extra_key": "blocked",
    "02_small_record": "blocked",
    "03_complement": "blocked",
    "04_too_few": "blocked",
    "05_note_changed": "blocked",
    "06_path_in_key": "blocked",
    "07_event_small": "blocked",
    "08_broken": "blocked",
    "09_negative_hours": "blocked",   # [추가] 음수 시간
    "10_total_lt_records": "blocked", # [추가] 사건 총수 < 해당 기록 수
}


def judge(path):
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return "blocked", "JSON 으로 읽을 수 없음"
    if not isinstance(summary, dict):
        return "blocked", "최상위 구조가 객체가 아님"
    try:
        check(summary)
        return "pass", ""
    except Halt as e:
        return "blocked", str(e)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    files = sorted(TEST_DIR.glob("*.json"))
    if not files:
        print("시험 파일이 없음: export/_leaktest/*.json 또는 cases/*.json")
        sys.exit(1)

    print(f"{'파일':<22}{'파이썬':<10}{'n8n 기대':<10}{'같음?':<6}사유(파이썬)")
    print("-" * 90)
    differ = 0
    for p in files:
        verdict, reason = judge(p)
        expected = N8N_EXPECTED.get(p.stem, "?")
        same = "O" if verdict == expected else "X"
        if same == "X":
            differ += 1
        print(f"{p.stem:<22}{verdict:<10}{expected:<10}{same:<6}{reason}")
    print("-" * 90)
    print(f"전체 {len(files)}개 중 판정이 다른 파일 {differ}개")
    print("판정이 다른 곳은 n8n 의 [추가] 검사(09, 10)에서만 나와야 정상")


if __name__ == "__main__":
    main()
