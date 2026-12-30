// ===== n8n 재검사 노드 (여러 파일 처리판) =====
// ecg_export.py 의 check() 와 같은 규칙을 n8n 안에서 한 번 더 적용한다.
// 들어온 파일마다 pass 또는 blocked 를 하나씩 내보낸다. blocked 이면 내용 없이 사유만.
// [추가] 표시: ecg_export.py 의 check() 에는 없고 n8n 쪽에서만 하는 검사.
// 본 워크플로(summary.json 하나)와 누출 시험(여러 파일) 둘 다 이 코드를 쓴다.

const MIN_CELL = 5;
const ALLOWED_KEYS = [
  "records_included", "monitored_hours",
  "records_with_vt_alarm", "records_with_svt_alarm", "records_with_review",
  "records_without_alarm",
  "vt_alarms_total", "svt_alarms_total", "review_total",
  "note",
];
const RECORD_COUNT_KEYS = [
  "records_with_vt_alarm", "records_with_svt_alarm",
  "records_with_review", "records_without_alarm",
];
const EVENT_COUNT_KEYS = ["vt_alarms_total", "svt_alarms_total", "review_total"];
const NOTE =
  "Aggregate counts only. A record count is shown only when it and the remaining records are both 5 or more; " +
  "otherwise it is <5 or hidden. Rhythm classification alarms only, not a clinical judgement or urgency.";

// ecg_export.py 의 FORBIDDEN 과 같은 정규식
const FORBIDDEN = [
  { re: /\bx\d{3,4}\b/i,                               what: "레코드 ID" },
  { re: /[A-Za-z]:[\\/]|\\\\|\/(home|mnt|Users)\//i,   what: "파일 경로" },
  { re: /start_sec|end_sec|\d+(\.\d+)?\s*s\s*~/i,      what: "사건 시각" },
  { re: /subject_id|file_name|diagnosis/i,             what: "환자 정보 필드" },
];

const isNum = (v) => typeof v === "number" && Number.isFinite(v);

function checkSummary(summary) {
  if (typeof summary !== "object" || summary === null || Array.isArray(summary)) {
    return ["최상위 구조가 객체가 아님"];
  }
  const reasons = [];

  // 1. 허용 목록 (모르는 키는 이름을 내보내지 않고 개수만)
  const extra = Object.keys(summary).filter((k) => !ALLOWED_KEYS.includes(k));
  if (extra.length) reasons.push(`허용 목록에 없는 항목 ${extra.length}개`);

  // 2. 값 형식, note 문구
  for (const [k, v] of Object.entries(summary)) {
    const name = ALLOWED_KEYS.includes(k) ? k : "알 수 없는 항목";
    if (k === "note") {
      if (v !== NOTE) reasons.push("note 가 정해둔 문구와 다름");
      continue;
    }
    if (!(isNum(v) || v === "<5" || v === "hidden")) {
      reasons.push(`${name} 값이 숫자, '<5', 'hidden' 이 아님`);
    }
  }

  // 3. 전체 기록 수
  const total = summary.records_included;
  if (!(Number.isInteger(total) && total >= MIN_CELL)) {
    reasons.push("records_included 가 없거나 5 미만");
  }

  // 4. 여집합 규칙: 해당과 나머지가 둘 다 5 이상일 때만 숫자
  if (Number.isInteger(total)) {
    for (const k of RECORD_COUNT_KEYS) {
      const v = summary[k];
      if (isNum(v) && !(v >= MIN_CELL && v <= total - MIN_CELL)) {
        reasons.push(`${k}: 해당 또는 나머지 기록이 5 미만이라 보이면 안 됨`);
      }
    }
  }

  // 5. 금지 패턴: 키와 값을 포함한 전체 글에서
  const text = JSON.stringify(summary);
  for (const p of FORBIDDEN) {
    if (p.re.test(text)) reasons.push(`내보낼 내용에 ${p.what} 형태가 보임`);
  }

  // 6. 사건 수 1~4는 (누출 시험 07 이후 ecg_export.py 에도 있음) "<5"로 가려져 있어야 함
  for (const k of EVENT_COUNT_KEYS) {
    const v = summary[k];
    if (isNum(v) && v > 0 && v < MIN_CELL) reasons.push(`${k}: 1~4가 가려지지 않음`);
  }

  // 7. [추가] 사건 총수는 그 사건이 있는 기록 수보다 작을 수 없음
  const pairs = [
    ["records_with_vt_alarm", "vt_alarms_total"],
    ["records_with_svt_alarm", "svt_alarms_total"],
    ["records_with_review", "review_total"],
  ];
  for (const [rec, tot] of pairs) {
    if (isNum(summary[rec]) && isNum(summary[tot]) && summary[tot] < summary[rec]) {
      reasons.push(`합계 불일치: ${tot} < ${rec}`);
    }
  }

  // 8. [추가] 감시 시간은 0 이상
  if (isNum(summary.monitored_hours) && summary.monitored_hours < 0) {
    reasons.push("monitored_hours 가 음수");
  }

  return [...new Set(reasons)];
}

// --- 들어온 파일마다 판정 ---
const items = $input.all();
const out = [];
for (let i = 0; i < items.length; i++) {
  const file = items[i].binary?.data?.fileName ?? `item ${i}`;
  let summary;
  try {
    const buf = await this.helpers.getBinaryDataBuffer(i, "data");
    summary = JSON.parse(buf.toString("utf8"));
  } catch (e) {
    out.push({ json: { file, status: "blocked", reasons: ["파일을 JSON으로 읽을 수 없음"] } });
    continue;
  }
  const reasons = checkSummary(summary);
  out.push({
    json: reasons.length
      ? { file, status: "blocked", reasons }
      : { file, status: "pass", summary },
  });
}
if (out.length === 0) {
  out.push({ json: { file: "(없음)", status: "blocked", reasons: ["읽은 파일이 없음"] } });
}
return out;
