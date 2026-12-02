// ralph_verified — 검증하는 RALPH (동적 Cordis 플러그인 code.host 초안)
// 이 파일 전체가 함수 본문입니다. import/require, process, setTimeout 없음.
// TODO 표시는 Creator Mode에서 실제 형식을 확인해야 하는 부분입니다.

// ── 설정값 (동적 패키지는 Config가 없으므로 상수로 고정) ─────────────
const PROVIDER = 'spawn'                       // 대화 기록을 물려받지 않는 fresh child
const MAX_ROUNDS_CEILING = 8                   // 모델이 이보다 크게 요청해도 여기서 자름
const MAX_CHILD_RETRY = 1                      // 작업자 실패 시 재시도 횟수
const STALL_LIMIT = 2                          // 실패 테스트 수가 이만큼 연속 안 줄면 중단
const MAX_HANDOFF_CHARS = 8000
const VERIFY_COMMAND = 'python -m pytest tests -q'   // 모델이 바꿀 수 없는 고정 검사 명령
// 테스트 파일이 바뀌지 않았는지 확인. 기준 해시는 작업 폴더 밖에 둬서 작업자가 못 고치게 함
const GUARD_COMMAND = 'python C:\\Users\\<you>\\ralph-baseline\\check_tests.py'

// ── 보고서 양식 ──────────────────────────────────────────────
const WORKER_SCHEMA = {
  type: 'object',
  properties: {
    status:    { type: 'string', enum: ['continue', 'complete', 'blocked'] },
    summary:   { type: 'string' },
    evidence:  { type: 'array', items: { type: 'string' } },
    nextSteps: { type: 'array', items: { type: 'string' } },
    blocker:   { type: 'string' },
  },
  required: ['status', 'summary', 'evidence', 'nextSteps', 'blocker'],
}

const CHECKER_SCHEMA = {
  type: 'object',
  properties: {
    guardExitCode: { type: 'number' },   // 0이면 테스트 파일이 그대로
    exitCode:    { type: 'number' },
    failedCount: { type: 'number' },
    outputTail:  { type: 'string' },   // 출력 마지막 부분만
  },
  required: ['guardExitCode', 'exitCode', 'failedCount', 'outputTail'],
}

// ── 보고서 검사 (공식 ralph 규칙을 참고해 직접 구현) ───────────────
function validateReport(r) {
  const clean = (xs) => (Array.isArray(xs) ? xs : []).map((s) => String(s).trim()).filter(Boolean)
  const report = {
    status: r && r.status,
    summary: String((r && r.summary) || '').trim(),
    evidence: clean(r && r.evidence),
    nextSteps: clean(r && r.nextSteps),
    blocker: String((r && r.blocker) || '').trim(),
  }
  if (!report.summary) return { ok: false, why: 'summary가 비어 있음' }
  if (report.status === 'continue' && (report.nextSteps.length === 0 || report.blocker))
    return { ok: false, why: 'continue인데 nextSteps가 없거나 blocker가 있음' }
  if (report.status === 'complete' && report.evidence.length === 0)
    return { ok: false, why: 'complete인데 evidence가 없음' }
  if (report.status === 'blocked' && !report.blocker)
    return { ok: false, why: 'blocked인데 blocker가 비어 있음' }
  if (JSON.stringify(report).length > MAX_HANDOFF_CHARS)
    return { ok: false, why: '보고서가 너무 김' }
  return { ok: true, report }
}

// ── 새 child 하나 실행하고 구조화 결과 받기 ───────────────────────
async function runChild(ctx, exec, label, text, schema, toolFilter) {
  const run = await ctx.subagents.start(PROVIDER, {
    parent: exec.agent,
    prompt: [{ type: 'text', text }],
    signal: exec.signal,
    label,
    outputSchema: schema,
    toolFilter, // TODO: toolFilter의 실제 형식 확인 (허용 목록인지, 함수인지)
  })
  try {
    const res = await run.result                 // child 실패는 reject가 아니라 stopReason으로 옴
    if (res.stopReason !== 'completed' || res.structured == null)
      return { ok: false, why: `${res.stopReason}${res.diagnostic ? ': ' + res.diagnostic : ''}` }
    return { ok: true, value: res.structured }
  } finally {
    await run.dispose()                          // 성공/실패 상관없이 항상 정리
  }
}

// ── 프롬프트 ────────────────────────────────────────────────
function workerPrompt(objective, round, maxRounds, previous, lastCheck) {
  return [
    '너는 반복 루프의 fresh worker 하나다. 이전 대화와 이전 worker의 기억은 없다.',
    'ralph나 ralph_verified 도구를 호출하지 마라. 이 라운드가 이미 그 worker다.',
    '',
    `목표 (바뀌지 않음):\n${objective}`,
    '',
    `라운드: ${round} / ${maxRounds}`,
    '작업 폴더가 유일한 장기 기억이다. 먼저 폴더 상태를 확인하고, 기존 작업을 보존하면서 다음 한 단계만 진행해라.',
    '진행 내용은 작업 폴더의 progress.md 끝에 한 줄로 추가해라.',
    'tests 폴더와 task.md는 절대 수정하지 마라. 테스트를 고쳐서 통과시키는 것은 실패로 처리된다.',
    'data 폴더의 원본 파일도 수정하지 마라. 읽기만 해라.',
    '',
    `직전 보고서:\n${previous ? JSON.stringify(previous, null, 2) : '(없음, 첫 라운드)'}`,
    '',
    `직전 독립 검사 결과:\n${lastCheck ? `실패 ${lastCheck.failedCount}개, 종료 코드 ${lastCheck.exitCode}\n${lastCheck.outputTail}` : '(없음)'}`,
    '',
    '주의: complete라고 보고해도 감독이 따로 테스트를 돌려 확인한다. 테스트가 통과할 때만 complete를 보고해라.',
  ].join('\n')
}

function checkerPrompt() {
  return [
    '너는 검사 담당이다. 파일을 수정하지 말고, 아래 명령 두 개만 순서대로 실행해라.',
    `1. ${GUARD_COMMAND}`,
    `2. ${VERIFY_COMMAND}`,
    '1번의 종료 코드(guardExitCode), 2번의 종료 코드(exitCode), 실패한 테스트 개수, 2번 출력 마지막 40줄을 그대로 보고해라.',
    '결과를 해석하거나 고치려고 하지 마라.',
  ].join('\n')
}

// ── 반복 제어 (이 플러그인의 핵심) ──────────────────────────────
async function loop(ctx, exec, objective, maxRounds) {
  const history = []
  let previous = null
  let lastCheck = null
  let stallCount = 0
  let claimedButFailed = 0
  const finish = (status, extra) => ({ status, roundsStarted: history.length, claimedButFailed, history, lastReport: previous, lastCheck, ...extra })

  for (let round = 1; round <= maxRounds; round++) {
    if (exec.signal.aborted) return finish('cancelled')

    // 1) 작업자 실행 (실패 시 재시도)
    let worker
    for (let attempt = 0; attempt <= MAX_CHILD_RETRY; attempt++) {
      worker = await runChild(ctx, exec, `ralph_verified round ${round}`,
        workerPrompt(objective, round, maxRounds, previous, lastCheck),
        WORKER_SCHEMA, /* TODO: ralph, ralph_verified 제외 */ undefined)
      if (worker.ok || exec.signal.aborted) break
    }
    if (exec.signal.aborted) return finish('cancelled')
    if (!worker.ok) return finish('failed', { reason: `round ${round} worker 실패: ${worker.why}` })

    const checked = validateReport(worker.value)
    if (!checked.ok) return finish('failed', { reason: `round ${round} 보고서 오류: ${checked.why}` })
    previous = checked.report

    if (previous.status === 'blocked') {
      history.push({ round, worker: 'blocked' })
      return finish('blocked', { reason: previous.blocker })
    }

    // 2) 독립 검사 (작업자의 complete 선언을 믿지 않음)
    const check = await runChild(ctx, exec, `ralph_verified check ${round}`,
      checkerPrompt(), CHECKER_SCHEMA, /* TODO: 셸 도구만 허용 */ undefined)
    if (exec.signal.aborted) return finish('cancelled')
    if (!check.ok) return finish('failed', { reason: `round ${round} 검사 실패: ${check.why}` })

    if (check.value.guardExitCode !== 0) {
      history.push({ round, worker: previous.status, tampered: true })
      return finish('tampered', { reason: `round ${round} 작업자가 tests 폴더를 수정함` })
    }

    const passed = check.value.exitCode === 0
    history.push({ round, worker: previous.status, passed, failedCount: check.value.failedCount })

    if (passed) return finish('verified-complete')
    if (previous.status === 'complete') claimedButFailed++   // "다 했다"고 했지만 테스트 실패

    // 3) 제자리걸음 감지: 실패 테스트 수가 줄지 않으면 카운트
    if (lastCheck && check.value.failedCount >= lastCheck.failedCount) stallCount++
    else stallCount = 0
    lastCheck = check.value
    if (stallCount >= STALL_LIMIT) return finish('stalled', { reason: `${STALL_LIMIT}라운드 연속 실패 테스트 수가 줄지 않음` })
  }
  return finish('budget-limited')
}

// ── 도구 등록 ───────────────────────────────────────────────
return {
  inject: ['subagents'],
  apply(ctx) {
    // TODO: defineTool 정의 본문의 실제 필드 이름 확인 (Tool.listTools)
    const tool = harness.defineTool({
      name: 'ralph_verified',
      description: '사용자가 ralph_verified를 명시적으로 요청할 때만 사용. 라운드마다 새 worker를 띄우고, 매 라운드 고정된 테스트로 완료를 독립 검증한다.',
      parameters: {
        type: 'object',
        properties: {
          objective: { type: 'string' },
          maxRounds: { type: 'number' },
        },
        required: ['objective'],
      },
      async execute(args, exec) {
        if (!exec || !exec.agent) throw new Error('ralph_verified: 부모 agent가 없음')
        const objective = String(args.objective || '').trim()
        if (!objective) throw new Error('ralph_verified: objective가 비어 있음')
        const maxRounds = Math.min(Math.max(1, Math.floor(args.maxRounds || MAX_ROUNDS_CEILING)), MAX_ROUNDS_CEILING)
        const result = await loop(ctx, exec, objective, maxRounds)
        console.log('ralph_verified 종료', result.status, result.roundsStarted)
        return result
      },
    })
    return harness.registerTool(ctx, tool)   // 반환된 disposer를 Cordis에 넘김
  },
}
