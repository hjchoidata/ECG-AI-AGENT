// ecg-report — 9주차: 외부 API 모델용 플러그인 (ECG Report preset), 10주차 수정
//
// 도구는 딱 하나: read_export_summary
//   - export/summary.json (출구 필터를 통과한 집계)만 읽는다
//   - 다른 파일, 다른 폴더, 셸은 없다
//   - 읽은 뒤에도 허용 목록을 한 번 더 검사한다 (출구 필터가 고장 나도 막히게)
//
// 이 preset 에는 셸 도구를 넣지 않는다. 셸이 있으면 모델이 데이터 폴더를 직접 열 수 있다.

import { existsSync, readFileSync } from 'node:fs'
import { join, isAbsolute } from 'node:path'

export const name = 'ecg-report'
export const inject = ['tools']

const ALLOWED_KEYS = new Set([
  'records_included', 'monitored_hours', 'records_with_vt_alarm', 'records_with_svt_alarm',
  'records_with_review', 'records_without_alarm', 'vt_alarms_total', 'svt_alarms_total',
  'review_total', 'note',
])
const RECORD_COUNT_KEYS = ['records_with_vt_alarm', 'records_with_svt_alarm', 'records_with_review', 'records_without_alarm']
const MIN_CELL = 5
const FORBIDDEN = [/\bx\d{3,4}\b/i, /[A-Za-z]:[\\/]/, /start_sec|end_sec/i, /subject_id|file_name|diagnosis/i]

const SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: { report: { type: 'string' } },
  required: ['report'],
}

export function apply(ctx, config = {}) {
  const labDir = String(config.labDir || '')
  if (!isAbsolute(labDir)) throw new Error('ecg-report: config.labDir 는 절대 경로여야 함')
  const summaryPath = join(labDir, 'export', 'summary.json')

  ctx.tools.register({
    name: 'read_export_summary',
    description:
      'Read the aggregate ECG summary that was approved for export (counts only; some record counts are <5 or hidden). ' +
      'This is the ONLY data available to you. There is no access to records, signals, names or times.',
    parameters: { type: 'object', additionalProperties: false, properties: {} },
    output: { schema: SCHEMA, render: (_a, v) => [{ type: 'text', text: v.report }] },
    async execute() {
      if (!existsSync(summaryPath)) return { report: 'ERROR: no exported summary yet. Ask the user to run the export on the local side.' }
      const text = readFileSync(summaryPath, 'utf8')
      let obj
      try { obj = JSON.parse(text) } catch { return { report: 'ERROR: summary file is not valid JSON. Refusing to read it.' } }
      const extra = Object.keys(obj).filter((k) => !ALLOWED_KEYS.has(k))
      if (extra.length) return { report: `ERROR: summary has unexpected fields (${extra.join(', ')}). Refusing to read it.` }
      if (FORBIDDEN.some((re) => re.test(text))) return { report: 'ERROR: summary contains a forbidden pattern. Refusing to read it.' }
      // [10주차] 값 모양과 여집합 규칙을 여기서도 확인 (출구 필터가 고장 나도 막히게)
      for (const [k, v] of Object.entries(obj)) {
        if (k === 'note') continue
        if (!(typeof v === 'number' || v === '<5' || v === 'hidden')) return { report: `ERROR: ${k} has an unexpected value. Refusing to read it.` }
      }
      const total = obj.records_included
      if (typeof total !== 'number' || total < MIN_CELL) return { report: 'ERROR: records_included is missing or below 5. Refusing to read it.' }
      for (const k of RECORD_COUNT_KEYS) {
        const v = obj[k]
        if (typeof v === 'number' && !(v >= MIN_CELL && v <= total - MIN_CELL)) {
          return { report: `ERROR: ${k} would reveal a small group. Refusing to read it.` }
        }
      }
      return { report: JSON.stringify(obj, null, 2) }
    },
  })
}
