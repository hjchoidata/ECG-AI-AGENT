// ecg-record-info — WFDB 헤더(.hea)를 읽어 레코드 기본 정보를 알려주는 Tool
// 파일 플러그인 형식 (2주차 ralph-verified.js v5와 같은 껍데기)
// 셸을 쓰지 않고 node:fs로 파일을 직접 읽는다 → 샌드박스 셸 문제를 피함

import { readFileSync, existsSync } from 'node:fs'
import { isAbsolute, join } from 'node:path'

export const name = 'ecg-record-info'
export const inject = ['tools']

// .hea 형식
//   첫 줄: <레코드 이름> <신호 수> <샘플링 주파수> <샘플 수>
//   신호 줄: <파일> <형식> <gain(baseline)/단위> <adc res> <adc zero> <초기값> <checksum> <block size> <채널 이름...>
//   '#'으로 시작하는 줄은 주석
export function parseHeader(text) {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter((l) => l && !l.startsWith('#'))
  if (lines.length === 0) throw new Error('헤더가 비어 있음')

  const head = lines[0].split(/\s+/)
  const record = head[0]
  const nSignals = Number(head[1])
  const fs = Number(String(head[2] ?? '').split('/')[0])   // "977" 또는 "977/..." 형식
  const nSamples = Number(head[3])
  if (!Number.isFinite(nSignals) || !Number.isFinite(fs) || !Number.isFinite(nSamples)) {
    throw new Error(`첫 줄 형식 오류: ${lines[0]}`)
  }

  const channels = []
  for (const line of lines.slice(1, 1 + nSignals)) {
    const parts = line.split(/\s+/)
    // 설명(채널 이름)은 9번째 칸부터. 칸이 모자라면 마지막 칸을 이름으로 본다
    const label = parts.length > 8 ? parts.slice(8).join(' ') : parts[parts.length - 1]
    channels.push(label)
  }

  return {
    record,
    samplingHz: fs,
    nSamples,
    durationSec: Math.round((nSamples / fs) * 10) / 10,
    nChannels: channels.length,
    channels,
    hasLeadII: channels.includes('II'),
  }
}

const RESULT_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  properties: {
    record: { type: 'string' },
    samplingHz: { type: 'number' },
    nSamples: { type: 'number' },
    durationSec: { type: 'number' },
    nChannels: { type: 'number' },
    channels: { type: 'array', items: { type: 'string' } },
    hasLeadII: { type: 'boolean' },
  },
  required: ['record', 'samplingHz', 'nSamples', 'durationSec', 'nChannels', 'channels', 'hasLeadII'],
}

export function apply(ctx) {
  ctx.tools.register({
    name: 'ecg_record_info',
    description:
      'ECG 레코드의 .hea 헤더를 읽어 샘플링 주파수, 길이, 채널 이름, II 유도 유무를 알려준다. ' +
      'dataDir는 절대 경로로 준다.',
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        dataDir: { type: 'string', description: '.hea 파일이 있는 폴더의 절대 경로' },
        record: { type: 'string', description: '레코드 이름 (예: x108)' },
      },
      required: ['dataDir', 'record'],
    },
    output: {
      schema: RESULT_SCHEMA,
      render(_args, v) {
        const text =
          `${v.record}: ${v.samplingHz} Hz, ${v.nSamples} 샘플 (${v.durationSec}초), ` +
          `채널 ${v.nChannels}개, II 유도 ${v.hasLeadII ? '있음' : '없음'}\n` +
          `채널: ${v.channels.join(', ')}`
        return [{ type: 'text', text }]
      },
    },
    async execute(args) {
      const dataDir = String(args.dataDir || '')
      const record = String(args.record || '').trim()
      if (!isAbsolute(dataDir)) throw new Error('dataDir는 절대 경로여야 함')
      if (!/^[A-Za-z0-9_]+$/.test(record)) throw new Error('record 이름 형식이 올바르지 않음')
      const path = join(dataDir, `${record}.hea`)
      if (!existsSync(path)) throw new Error(`파일 없음: ${path}`)
      return parseHeader(readFileSync(path, 'utf8'))
    },
  })
}
