import { expect, mock, test } from 'claude-code/testing'

const PANE = {
  plugin: 'kit-stack',
  component: 'Pane',
  requestId: 'kit-stack',
  props: {
    title: 'Agent stack',
    isFocused: false,
    bodyColumns: 80,
    placement: 'dock',
    scroll: { offset: 0, bodyRows: 20 },
    view: {},
  },
  surface: 'terminal',
} as const

const run = (slug: string, state: string, sid: string | null) => ({
  slug, state, steps_done: 1, steps_total: 3, current_step: '2. goal',
  session_id: sid, pid: 1, branch: `sup-${slug}`, worktree: `/w/${slug}`,
  started_at: 'x', log: '/l',
})
const JSON_OUT = JSON.stringify({
  projects: [
    { name: 'alpha', path: '/a', runs: [run('a1', 'running', 's1'), run('a2', 'done', 's2')] },
    { name: 'beta', path: '/b', runs: [run('b1', 'blocked', null)] },
  ],
})

const stubs = (on: any, out: any) => {
  on('command.register', () => ({ value: { command: 'stack' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('clock.every', () => ({ value: 1 }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('process.run', () => ({ value: out }))
}
const start = ($: any) => $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })

test('lists projects and runs, resume hint only for non-running with session', async ($, on) => {
  stubs(on, { exitCode: 0, stdout: JSON_OUT, stderr: '' })
  await start($)
  const ui = await $.ui.mount(PANE)
  expect(await ui.find({ type: 'Button', text: /alpha/ })).toBeTruthy()
  expect(await ui.find({ type: 'Button', text: /beta/ })).toBeTruthy()
  for (const s of ['a1', 'a2', 'b1']) expect(await ui.find({ type: 'Text', text: new RegExp(s + ' ') })).toBeTruthy()
  expect(await ui.find({ type: 'Text', text: /cd '\/w\/a2' && claude --resume 's2'/ })).toBeTruthy()
  expect(await ui.find({ type: 'Text', text: /claude --resume s1/ })).toBeFalsy()
  await ui.unmount()
})

test('toggling a project hides its rows', async ($, on) => {
  stubs(on, { exitCode: 0, stdout: JSON_OUT, stderr: '' })
  await start($)
  const ui = await $.ui.mount(PANE)
  await ui.press({ key: 'p:alpha' })
  expect(await ui.find({ type: 'Text', text: /a1 / })).toBeFalsy()
  expect(await ui.find({ type: 'Text', text: /b1 / })).toBeTruthy()
  await ui.unmount()
})

test('the collapsed set outlives the drawing (a reload)', async ($, on) => {
  stubs(on, { exitCode: 0, stdout: JSON_OUT, stderr: '' })
  await start($)
  const first = await $.ui.mount(PANE)
  await first.press({ key: 'p:beta' })
  await first.unmount()
  const ui = await $.ui.mount(PANE)
  expect(await ui.find({ type: 'Text', text: /b1 / })).toBeFalsy()
  expect(await ui.find({ type: 'Text', text: /a1 / })).toBeTruthy()
  await ui.unmount()
})

test('a failing command shows its first stderr line', async ($, on) => {
  stubs(on, { exitCode: 2, stdout: '', stderr: '\nboom: bad\nmore' })
  await start($)
  const ui = await $.ui.mount(PANE)
  expect((await ui.find({ type: 'Text', text: /boom/ }))?.text).toBe('boom: bad')
  await ui.unmount()
})

test('invalid JSON shows an error line', async ($, on) => {
  stubs(on, { exitCode: 0, stdout: 'not json', stderr: '' })
  await start($)
  const ui = await $.ui.mount(PANE)
  expect(await ui.find({ type: 'Text', text: /agent-kit status/ })).toBeTruthy()
  await ui.unmount()
})

test('null current_step and null runs do not crash', async ($, on) => {
  const r = { ...run('n1', 'done', null), current_step: null }
  const out = JSON.stringify({ projects: [{ name: 'gamma', runs: [r] }, { name: 'delta', runs: null }, null] })
  stubs(on, { exitCode: 0, stdout: out, stderr: '' })
  await start($)
  const ui = await $.ui.mount(PANE)
  expect(await ui.find({ type: 'Text', text: /n1 / })).toBeTruthy()
  expect(await ui.find({ type: 'Button', text: /delta/ })).toBeTruthy()
  await ui.unmount()
})

const counted = (on: any) => {
  const n = { run: 0, every: [] as number[] }
  on('command.register', () => ({ value: { command: 'stack' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_: any, e: any) => ({ cwd: e.cwd }))
  on('process.run', () => {
    n.run++
    return { value: { exitCode: 0, stdout: JSON_OUT, stderr: '' } }
  })
  return n
}

test('pane closed: no status run and no ticker', async ($, on) => {
  const n = counted(on)
  const clock = mock.clock(on)
  await start($)
  await clock.advance(60000)
  expect(n.run).toBe(0)
})

test('/stack starts one 10 s ticker and fetches once', async ($, on) => {
  const n = counted(on)
  on('command.run', () => ({ text: '' }))
  const clock = mock.clock(on)
  await start($)
  expect(n.run).toBe(0)
  await $.command.run({ name: 'stack', args: '' })
  expect(n.run).toBe(1)
  await clock.advance(20000)
  expect(n.run).toBe(3)
})

test('mounting the pane fetches once and ticks every 10 s', async ($, on) => {
  const n = counted(on)
  const clock = mock.clock(on)
  await start($)
  expect(n.run).toBe(0)
  const ui = await $.ui.mount(PANE)
  expect(n.run).toBe(1)
  await clock.advance(30000)
  expect(n.run).toBe(4)
  await ui.unmount()
})

test('the ticker stops once the pane is no longer rendered', async ($, on) => {
  const n = counted(on)
  const clock = mock.clock(on)
  await start($)
  const ui = await $.ui.mount(PANE)
  await ui.unmount()
  await clock.advance(60000)
  const stopped = n.run
  expect(stopped).toBeLessThan(5)
  await clock.advance(60000)
  expect(n.run).toBe(stopped)
})
