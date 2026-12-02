// 가짜 ctx.shell로 shell-probe의 흐름을 확인하는 스모크 테스트
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import * as probe from '../plugins/shell-probe.js'

const work = mkdtempSync(join(tmpdir(), 'w4-work-'))
const outside = mkdtempSync(join(tmpdir(), 'w4-out-'))
writeFileSync(join(work, 'hello.txt'), 'week4 read test')

// read-only 샌드박스를 흉내: 읽기는 성공, 쓰기(Set-Content)는 거부
const fakeShell = {
  resolve: (req) => ({ ...req }),
  run: async (spec) => {
    const write = spec.command.startsWith('Set-Content')
    return {
      exitCode: write ? 1 : 0,
      stdout: { text: write ? '' : 'week4 read test' },
      stderr: { text: write ? 'Access to the path is denied.' : '' },
      sandbox: { mode: 'read-only', denied: write, enforcement: 'fake' },
    }
  },
}

const tools = new Map()
probe.apply({ tools: { register: (t) => tools.set(t.name, t) }, shell: fakeShell },
  { toolName: 'probe_ro', workDir: work, outsideDir: outside })

const t = tools.get('probe_ro')
const v = await t.execute({})
console.log(t.output.render({}, v)[0].text)

try { probe.apply({ tools: { register() {} }, shell: fakeShell }, { toolName: 'x', workDir: 'rel', outsideDir: outside }); console.log('FAIL') }
catch (e) { console.log('\n설정 거부 OK:', e.message) }
