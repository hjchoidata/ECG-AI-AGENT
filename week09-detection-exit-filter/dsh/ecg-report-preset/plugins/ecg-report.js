// ecg-report — 9주차: 외부 API 모델용 플러그인 (ECG Report preset)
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
      'Read the aggregate ECG summary that was approved for export (counts and rates only). ' +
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
      return { report: JSON.stringify(obj, null, 2) }
    },
  })
}
