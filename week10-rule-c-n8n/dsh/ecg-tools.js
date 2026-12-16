// ecg-tools — 7주차: ecg_pipeline.py 를 부르는 DSH 파일 플러그인 (9주차에 도구 2개 추가)
//
// 도구 네 개 (ECG Local preset 전용. 외부 API 모델 preset 에는 절대 붙이지 않는다)
//   ecg_list_records   : data 폴더에 있는 레코드 이름 목록
//   ecg_analyze        : 레코드 하나에 파이프라인 단계(load/quality/filter/rpeak/features/all) 실행
//   ecg_detect         : [9주차] 기록 전체에서 VT/SVT 사건 찾기 (사건 시각 = L1, 로컬 전용)
//   ecg_export_summary : [9주차] 출구 필터(ecg_export.py) 실행 → export/summary.json
//
// 설계 메모
//   - 모델은 "레코드 이름"과 "단계"만 고른다. 파이썬 경로, 스크립트 경로, PATH는 config로 고정.
//   - 파이썬은 ctx.shell 이 아니라 node:child_process 로 직접 실행한다.
//     4주차에 플러그인이 ctx.shell 을 부르면 작업 폴더가 DSH 실행 폴더로 잡혀서
//     ecg-lab\work 에 중간 결과를 못 쓰는 문제가 있었기 때문.
//     대신 샌드박스 밖에서 돈다 → 그래서 실행할 수 있는 것을 이 파일 안에서 좁힌다
//     (정해진 exe + 정해진 스크립트 + 검사한 인자만).
//   - 실패는 숨기지 않는다. 결과 맨 앞에 "ERROR"를 붙이고, 크래시면 "결과 없음"을 분명히 쓴다.

import { spawnSync } from 'node:child_process'
import { existsSync, readdirSync } from 'node:fs'
import { join, dirname, isAbsolute } from 'node:path'

export const name = 'ecg-tools'
export const inject = ['tools']

const STEPS = ['all', 'load', 'quality', 'filter', 'rpeak', 'rpeak_check', 'features']
const RECORD_RE = /^[A-Za-z0-9_]{1,32}$/

const REPORT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: { report: { type: 'string' } },
  required: ['report'],
}
const renderReport = (_args, v) => [{ type: 'text', text: v.report }]

function runPython(cfg, scriptPath, args, timeoutMs) {
  const envDir = dirname(cfg.python)
  const env = {
    ...process.env,
    // 6주차 크래시 원인: conda activate 없이 부르면 다른 환경의 DLL을 집는다 → 길을 직접 붙인다
    PATH: [envDir, join(envDir, 'Library', 'bin'), join(envDir, 'Scripts'), process.env.PATH || ''].join(';'),
    PYTHONIOENCODING: 'utf-8',
    TABPFN_MODEL_VERSION: 'v2',
  }
  return spawnSync(cfg.python, [scriptPath, ...args], {
    cwd: cfg.labDir,
    env,
    encoding: 'utf8',
    timeout: timeoutMs,
    windowsHide: true,
    maxBuffer: 16 * 1024 * 1024,
  })
}

function runPipeline(cfg, step, record) {
  return runPython(cfg, cfg.script, [step, '--record', record, '--seconds', String(cfg.seconds)], cfg.timeoutMs)
}

function crashReport(step, record, r) {
  const code = r.status
  const hex = typeof code === 'number' ? '0x' + (code >>> 0).toString(16) : 'none'
  const why = r.error ? String(r.error.message || r.error) : (r.signal ? `signal ${r.signal}` : `exit code ${code} (${hex})`)
  const errTail = String(r.stderr || '').trim().split(/\r?\n/).slice(-5).join('\n')
  return [
    'ERROR: the analysis script CRASHED. NO RESULTS WERE PRODUCED.',
    'Do not say the analysis is complete. Tell the user it failed and show the reason below.',
    `step: ${step}`,
    `record: ${record}`,
    `reason: ${why}`,
    errTail ? `stderr (last lines):\n${errTail}` : '',
  ].filter(Boolean).join('\n')
}

function formatResult(out) {
  if (!out.ok) {
    return [
      'ERROR: the step FAILED. NO RESULTS for this step.',
      'Do not say the analysis is complete.',
      `step: ${out.step}`,
      `record: ${out.record}`,
      `error: ${out.error}`,
      out.hint ? `what to do: ${out.hint}` : '',
    ].filter(Boolean).join('\n')
  }
  const lines = [`OK: step "${out.step}" finished for record ${out.record}.`]
  const results = out.results || { [out.step]: out.result }
  const feat = results.features
  if (feat && feat.rpeak_reliability === '낮음') {
    lines.unshift(
      'WARNING: heart rate could NOT be measured reliably for this record (R-peak detection has long gaps).',
      'Do not report any heart rate number or rhythm judgement. Say it could not be measured and give the warning text below.'
    )
  }
  for (const [step, res] of Object.entries(results)) {
    lines.push(`[${step}]`)
    for (const [k, v] of Object.entries(res || {})) {
      if (k === 'labels') continue
      lines.push(`  ${k}: ${Array.isArray(v) ? (v.length ? v.join(', ') : 'none') : v}`)
    }
    if (res && res.labels) {
      lines.push('  labels (decided by code rules — use these words, do not re-interpret the numbers):')
      for (const [k, v] of Object.entries(res.labels)) lines.push(`    ${k}: ${v}`)
    }
  }
  return lines.join('\n')
}

function formatDetect(out) {
  if (!out.ok) return formatResult(out)
  const r = out.result
  const fmt = (e) => `${e.type ? e.type + ' ' : ''}${e.start_sec}s ~ ${e.end_sec}s`
  const lines = [
    `OK: detection finished for record ${out.record}.`,
    `overall (decided by code — use these words): ${r.labels.overall}`,
    `record length: ${r.monitored_min} min of ECG (this is NOT how long the analysis took)`,
    `number of VT alarm episodes: ${r.vt_alarm_count}`,
    `number of SVT alarm episodes: ${r.svt_alarm_count}`,
    'how an alarm is made: every alarm episode means 2 or 3 of the 3 models agreed. Never say "1 model detected it".',
    ...r.alarms.map((e) => `  - ${fmt(e)}`),
    `number of review-needed episodes: ${r.review_count} (NOT an alarm: no alarm there, but at least one model said VT; a clinician should check)`,
    ...r.review_needed.map((e) => `  - ${fmt(e)}`),
    `note: ${r.label_note}`,
    'Times are personal data: keep them in this local conversation only.',
    'Do not add your own medical advice such as "treatment needed". Report only what is written here.',
  ]
  if (r.vt_alarm_count + r.svt_alarm_count > r.alarms.length || r.review_count > r.review_needed.length) {
    lines.push('(list truncated to the first 20 items)')
  }
  return lines.join('\n')
}

// [10주차] 1막 시연에서 qwen 이 요약 JSON 의 "<5" 를 27 로 바꿔 말했다.
// 원문 JSON 대신 한 줄에 값 하나, 가린 값은 숫자처럼 보이지 않게 풀어 쓴다.
const EXPORT_LABELS = {
  records_included: 'records included',
  monitored_hours: 'total ECG length (hours)',
  records_with_vt_alarm: 'records with a VT alarm',
  records_with_svt_alarm: 'records with an SVT alarm',
  records_with_review: 'records with review-needed parts',
  records_without_alarm: 'records with no alarm',
  vt_alarms_total: 'VT alarm episodes (total)',
  svt_alarms_total: 'SVT alarm episodes (total)',
  review_total: 'review-needed episodes (total)',
}
function formatExport(out) {
  const s = out.summary
  const show = (v) =>
    v === '<5' ? 'HIDDEN (between 1 and 4; do NOT replace with a number)'
      : v === 'hidden' ? 'HIDDEN (suppressed; do NOT replace with a number or work it out)'
        : String(v)
  return [
    `OK: summary file written by code (${s.records_included} records). This file, not your words, is what may leave this computer.`,
    ...Object.entries(EXPORT_LABELS).map(([k, label]) => `- ${label}: ${show(s[k])}`),
    'Report each value exactly as written. HIDDEN values must stay HIDDEN.',
  ].join('\n')
}

export function apply(ctx, config = {}) {
  const cfg = {
    python: config.python,
    labDir: config.labDir,
    script: config.script || (config.labDir ? join(config.labDir, 'ecg_pipeline.py') : ''),
    seconds: Number(config.seconds || 60),
    timeoutMs: Number(config.timeoutMs || 120000),
    detectTimeoutMs: Number(config.detectTimeoutMs || 900000),
  }
  for (const k of ['python', 'labDir', 'script']) {
    if (!isAbsolute(String(cfg[k] || ''))) throw new Error(`ecg-tools: config.${k} 는 절대 경로여야 함`)
  }
  const dataDir = join(cfg.labDir, 'data')

  ctx.tools.register({
    name: 'ecg_list_records',
    description: 'List the ECG record names that can be analyzed. No arguments.',
    parameters: { type: 'object', additionalProperties: false, properties: {} },
    output: { schema: REPORT_SCHEMA, render: renderReport },
    async execute() {
      if (!existsSync(dataDir)) return { report: 'ERROR: data folder not found.' }
      const names = readdirSync(dataDir).filter((f) => f.endsWith('.hea')).map((f) => f.slice(0, -4)).sort()
      if (names.length === 0) return { report: 'No records found.' }
      const shown = names.slice(0, 50)
      return { report: `${names.length} record(s): ${shown.join(', ')}${names.length > 50 ? ' ...' : ''}` }
    },
  })

  ctx.tools.register({
    name: 'ecg_analyze',
    description:
      'Analyze one ECG record. Give the record name only (e.g. x0014), never a path. ' +
      'step "all" runs load -> quality -> filter -> rpeak -> rpeak_check -> features in order (use this by default). ' +
      'Returns summary numbers and labels decided by code. If the result starts with ERROR, the analysis failed.',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        record: { type: 'string', description: 'record name, e.g. x0014' },
        step: { type: 'string', enum: STEPS, description: 'pipeline step; default "all"' },
      },
      required: ['record'],
    },
    output: { schema: REPORT_SCHEMA, render: renderReport },
    async execute(args) {
      const record = String(args.record || '').trim()
      const step = STEPS.includes(args.step) ? args.step : 'all'
      if (!RECORD_RE.test(record)) {
        return { report: `ERROR: invalid record name "${record}". Use only the name like x0014, not a path.` }
      }

      const r = runPipeline(cfg, step, record)

      // 파이썬이 JSON 을 못 내고 끝났으면 = 크래시
      let out = null
      try { out = JSON.parse(String(r.stdout || '')) } catch { out = null }
      if (!out) return { report: crashReport(step, record, r) }
      return { report: formatResult(out) }
    },
  })

  ctx.tools.register({
    name: 'ecg_detect',
    description:
      'Find tachycardia episodes (VT / SVT) in one whole ECG record. Give the record name only (e.g. x0014). ' +
      'Slow: can take several minutes for long records. Returns alarms (at least 2 of 3 models agree) and review-needed parts ' +
      '(no alarm but one model said VT). If the result starts with ERROR, detection failed.',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: { record: { type: 'string', description: 'record name, e.g. x0014' } },
      required: ['record'],
    },
    output: { schema: REPORT_SCHEMA, render: renderReport },
    async execute(args) {
      const record = String(args.record || '').trim()
      if (!RECORD_RE.test(record)) {
        return { report: `ERROR: invalid record name "${record}". Use only the name like x0014, not a path.` }
      }
      const r = runPython(cfg, join(cfg.labDir, 'ecg_detect.py'), ['--record', record], cfg.detectTimeoutMs)
      let out = null
      try { out = JSON.parse(String(r.stdout || '')) } catch { out = null }
      if (!out) return { report: crashReport('detect', record, r) }
      return { report: formatDetect(out) }
    },
  })

  ctx.tools.register({
    name: 'ecg_export_summary',
    description:
      'Build the aggregate summary file that may leave this computer (counts only, no record names, no times). ' +
      'Uses detection results already computed with ecg_detect. No arguments.',
    parameters: { type: 'object', additionalProperties: false, properties: {} },
    output: { schema: REPORT_SCHEMA, render: renderReport },
    async execute() {
      const r = runPython(cfg, join(cfg.labDir, 'ecg_export.py'), [], cfg.timeoutMs)
      let out = null
      try { out = JSON.parse(String(r.stdout || '')) } catch { out = null }
      if (!out) return { report: crashReport('export', '-', r) }
      if (!out.ok) return { report: `ERROR: export STOPPED by the exit filter. Nothing was written.\nreason: ${out.error}` }
      return { report: formatExport(out) }
    },
  })
}
