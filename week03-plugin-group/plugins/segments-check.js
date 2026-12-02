// segments-check — segments.csv가 전처리 규칙을 지키는지 검사하는 Tool
// 2주차 테스트 중 "파일만 보고 판단할 수 있는" 규칙을 옮겼다

import { readFileSync, existsSync } from 'node:fs'
import { isAbsolute } from 'node:path'

export const name = 'segments-check'
export const inject = ['tools']

const COLUMNS = ['record', 'start_sample', 'end_sample', 'label', 'split']
const LABELS = new Set(['VT', 'SVT', 'NON_TACHY'])
const SPLITS = new Set(['train', 'val', 'test'])
const WINDOW = 9770

export function checkSegments(text) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim() !== '')
  const header = (lines[0] ?? '').split(',').map((s) => s.trim())
  const rows = lines.slice(1).map((l) => l.split(',').map((s) => s.trim()))

  const checks = []
  const add = (rule, passed, detail) => checks.push({ rule, passed, detail })

  add('열 순서', header.join(',') === COLUMNS.join(','), `헤더: ${header.join(',')}`)

  const badLen = rows.filter((r) => Number(r[2]) - Number(r[1]) !== WINDOW)
  add('조각 길이 9770', badLen.length === 0, `어긋난 행 ${badLen.length}개`)

  const badLabel = rows.filter((r) => !LABELS.has(r[3]))
  add('라벨 3종', badLabel.length === 0, `잘못된 라벨 ${badLabel.length}개`)

  const badSplit = rows.filter((r) => !SPLITS.has(r[4]))
  add('split 3종', badSplit.length === 0, `잘못된 split ${badSplit.length}개`)

  const splitsOf = new Map()
  for (const r of rows) {
    if (!splitsOf.has(r[0])) splitsOf.set(r[0], new Set())
    splitsOf.get(r[0]).add(r[4])
  }
  const leaked = [...splitsOf].filter(([, s]) => s.size > 1).map(([rec]) => rec)
  add('환자(레코드) 단위 분할', leaked.length === 0, leaked.length ? `두 split에 걸친 레코드: ${leaked.join(', ')}` : '누수 없음')

  const counts = {}
  for (const r of rows) {
    counts[r[4]] ??= { VT: 0, SVT: 0, NON_TACHY: 0 }
    if (LABELS.has(r[3])) counts[r[4]][r[3]] += 1
  }

  return {
    totalRows: rows.length,
    nRecords: splitsOf.size,
    allPassed: checks.every((c) => c.passed),
    checks,
    countsBySplit: Object.entries(counts).map(([split, c]) => ({ split, ...c })),
  }
}

const RESULT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    totalRows: { type: 'number' },
    nRecords: { type: 'number' },
    allPassed: { type: 'boolean' },
    checks: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          rule: { type: 'string' },
          passed: { type: 'boolean' },
          detail: { type: 'string' },
        },
        required: ['rule', 'passed', 'detail'],
      },
    },
    countsBySplit: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        properties: {
          split: { type: 'string' },
          VT: { type: 'number' },
          SVT: { type: 'number' },
          NON_TACHY: { type: 'number' },
        },
        required: ['split', 'VT', 'SVT', 'NON_TACHY'],
      },
    },
  },
  required: ['totalRows', 'nRecords', 'allPassed', 'checks', 'countsBySplit'],
}

export function apply(ctx) {
  ctx.tools.register({
    name: 'segments_check',
    description:
      'segments.csv가 전처리 규칙(열 순서, 조각 길이 9770, 라벨 3종, split 3종, 레코드 단위 분할)을 ' +
      '지키는지 검사하고 split별 라벨 개수를 알려준다. csvPath는 절대 경로로 준다.',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        csvPath: { type: 'string', description: 'segments.csv의 절대 경로' },
      },
      required: ['csvPath'],
    },
    output: {
      schema: RESULT_SCHEMA,
      render(_args, v) {
        const lines = [`segments_check: ${v.allPassed ? '전부 통과' : '실패 있음'} (${v.totalRows}행, 레코드 ${v.nRecords}개)`]
        for (const c of v.checks) lines.push(`${c.passed ? '✓' : '✗'} ${c.rule} — ${c.detail}`)
        for (const s of v.countsBySplit) lines.push(`${s.split}: VT ${s.VT}, SVT ${s.SVT}, NON_TACHY ${s.NON_TACHY}`)
        return [{ type: 'text', text: lines.join('\n') }]
      },
    },
    async execute(args) {
      const csvPath = String(args.csvPath || '')
      if (!isAbsolute(csvPath)) throw new Error('csvPath는 절대 경로여야 함')
      if (!existsSync(csvPath)) throw new Error(`파일 없음: ${csvPath}`)
      return checkSegments(readFileSync(csvPath, 'utf8'))
    },
  })
}
