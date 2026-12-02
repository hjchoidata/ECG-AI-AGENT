// shell-probe — 같은 파일을 두 가지 길(ctx.shell / node:fs)로 읽고 써보는 실험용 Tool
// 한 파일을 YAML config만 바꿔 여러 번 등록한다 (toolName으로 구분)
//   - 그룹 밖에 두면 호스트의 ctx.shell 사용
//   - isolate 그룹 안에 두면 그 그룹의 ctx.shell(그룹 전용 정책) 사용

import { readFileSync, writeFileSync, existsSync } from 'node:fs'
import { join, isAbsolute } from 'node:path'

export const name = 'shell-probe'
export const inject = ['tools', 'shell']

const q = (p) => `'${String(p).replace(/'/g, "''")}'`   // PowerShell 작은따옴표 이스케이프

function tail(out) {
  const text = out && typeof out.text === 'string' ? out.text : ''
  return text.trim().slice(-300)
}

async function viaShell(ctx, workDir, command) {
  try {
    // TODO(확인): tool-pwsh가 resolve()에 넘기는 필드와 같게 맞출 것
    const spec = ctx.shell.resolve({ command, workdir: workDir, timeoutMs: 30000 })
    const r = await ctx.shell.run(spec)
    return {
      ok: r.exitCode === 0,
      exitCode: r.exitCode ?? -1,
      sandboxMode: r.sandbox?.mode ?? '(정보 없음)',
      denied: r.sandbox?.denied === undefined ? '(정보 없음)' : String(r.sandbox.denied),
      enforcement: r.sandbox?.enforcement === undefined ? '(정보 없음)' : JSON.stringify(r.sandbox.enforcement).slice(0, 200),
      output: tail(r.exitCode === 0 ? r.stdout : r.stderr) || tail(r.stdout),
    }
  } catch (e) {
    return { ok: false, exitCode: -1, sandboxMode: '(실행 실패)', denied: '-', enforcement: '-', output: String(e?.message ?? e).slice(0, 300) }
  }
}

function viaFs(fn) {
  try {
    return { ok: true, exitCode: 0, sandboxMode: '(적용 안 됨)', denied: '-', enforcement: '-', output: String(fn() ?? '').trim().slice(0, 300) }
  } catch (e) {
    return { ok: false, exitCode: -1, sandboxMode: '(적용 안 됨)', denied: '-', enforcement: '-', output: String(e?.message ?? e).slice(0, 300) }
  }
}

const ROW = {
  type: 'object',
  additionalProperties: false,
  properties: {
    test: { type: 'string' },
    path: { type: 'string' },
    ok: { type: 'boolean' },
    exitCode: { type: 'number' },
    sandboxMode: { type: 'string' },
    denied: { type: 'string' },
    enforcement: { type: 'string' },
    output: { type: 'string' },
  },
  required: ['test', 'path', 'ok', 'exitCode', 'sandboxMode', 'denied', 'enforcement', 'output'],
}

export function apply(ctx, config = {}) {
  const toolName = config.toolName || 'shell_probe'
  const workDir = config.workDir
  const outsideDir = config.outsideDir
  if (!isAbsolute(String(workDir || '')) || !isAbsolute(String(outsideDir || ''))) {
    throw new Error(`${toolName}: config.workDir와 config.outsideDir는 절대 경로여야 함`)
  }

  ctx.tools.register({
    name: toolName,
    description:
      `[4주차 실험] ${toolName}: 정해진 테스트 폴더에서 셸(ctx.shell)과 node:fs로 파일 읽기/쓰기를 시도하고 ` +
      '각 시도가 성공했는지, 어떤 샌드박스 모드가 적용됐는지 보고한다. 인자 없음.',
    parameters: { type: 'object', additionalProperties: false, properties: {} },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: { tool: { type: 'string' }, results: { type: 'array', items: ROW } },
        required: ['tool', 'results'],
      },
      render(_args, v) {
        const lines = [`${v.tool} 결과`]
        for (const r of v.results) {
          lines.push(`${r.ok ? '✅' : '❌'} ${r.test} | 모드: ${r.sandboxMode} | denied: ${r.denied} | exit ${r.exitCode}`)
          lines.push(`   enforcement: ${r.enforcement}`)
          if (r.output) lines.push(`   ${r.output.replace(/\s+/g, ' ').slice(0, 160)}`)
        }
        return [{ type: 'text', text: lines.join('\n') }]
      },
    },
    async execute() {
      const inRead = join(workDir, 'hello.txt')
      const inWrite = join(workDir, `${toolName}-shell.txt`)
      const outWrite = join(outsideDir, `${toolName}-shell.txt`)
      const fsOutWrite = join(outsideDir, `${toolName}-fs.txt`)
      const stamp = new Date().toISOString()

      // DSH를 실행한 폴더: 세션 정보가 없을 때 쓰기 경계로 쓰일 수 있는 후보
      const procCwd = process.cwd()
      const cwdWrite = join(procCwd, `${toolName}-cwd-test.txt`)
      // 쓰기 실패를 숨기지 않도록: 오류가 나면 바로 중단하고, 실제로 파일이 생겼는지까지 확인
      const write = (p) =>
        `$ErrorActionPreference = 'Stop'; Set-Content -LiteralPath ${q(p)} -Value ${q(stamp)}; ` +
        `if (Test-Path -LiteralPath ${q(p)}) { 'written' } else { throw 'file not created' }`

      const results = [
        { test: '셸: 작업 폴더 읽기', path: inRead, ...(await viaShell(ctx, workDir, `$ErrorActionPreference = 'Stop'; Get-Content -LiteralPath ${q(inRead)}`)) },
        { test: '셸: 작업 폴더 쓰기', path: inWrite, ...(await viaShell(ctx, workDir, write(inWrite))) },
        { test: '셸: 작업 폴더 밖 쓰기', path: outWrite, ...(await viaShell(ctx, workDir, write(outWrite))) },
        { test: '셸: DSH 실행 폴더 쓰기', path: cwdWrite, ...(await viaShell(ctx, workDir, write(cwdWrite))) },
        { test: 'fs: 작업 폴더 밖 쓰기 (비교)', path: fsOutWrite, ...viaFs(() => { writeFileSync(fsOutWrite, stamp); return existsSync(fsOutWrite) ? 'written' : '' }) },
      ]
      return { tool: toolName, results }
    },
  })
}
