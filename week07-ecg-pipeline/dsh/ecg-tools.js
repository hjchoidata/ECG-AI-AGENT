// ecg-tools — 7주차: ecg_pipeline.py 를 부르는 DSH 파일 플러그인
//
// 도구 두 개
//   ecg_list_records  : data 폴더에 있는 레코드 이름 목록
//   ecg_analyze       : 레코드 하나에 파이프라인 단계(load/quality/filter/rpeak/features/all) 실행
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

function runPipeline(cfg, step, record) {
  const envDir = dirname(cfg.python)
  const env = {
    ...process.env,
    // 6주차 크래시 원인: conda activate 없이 부르면 다른 환경의 DLL을 집는다 → 길을 직접 붙인다
    PATH: [envDir, join(envDir, 'Library', 'bin'), join(envDir, 'Scripts'), process.env.PATH || ''].join(';'),
    PYTHONIOENCODING: 'utf-8',
  }
  const r = spawnSync(cfg.python, [cfg.script, step, '--record', record, '--seconds', String(cfg.seconds)], {
    cwd: cfg.labDir,
    env,
    encoding: 'utf8',
    timeout: cfg.timeoutMs,
    windowsHide: true,
  })
  return r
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

export function apply(ctx, config = {}) {
  const cfg = {
    python: config.python,
    labDir: config.labDir,
    script: config.script || (config.labDir ? join(config.labDir, 'ecg_pipeline.py') : ''),
    seconds: Number(config.seconds || 60),
    timeoutMs: Number(config.timeoutMs || 120000),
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
}
