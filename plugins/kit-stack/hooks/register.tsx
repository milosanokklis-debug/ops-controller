import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

import type { Stack } from '../types'

const PANE = 'kit-stack'
const collapsed = atom({ plugin: 'kit-stack', key: 'collapsed' } as const, [], {
  shape: 'collapsed-1',
})
const stack = atom({ plugin: 'kit-stack', key: 'stack' } as const, null, {
  shape: 'stack-1',
})

let ticker: { cancel: () => void } | null = null
let inFlight = false

const MAX_UNDRAWN_TICKS = 3
let undrawnTicks = 0

// No event reaches us when the engine drops a pane after a failed draw (ui.close origin `unload`
// skips plugin hooks), so the ticker also stops when the pane has not drawn for 3 ticks.
const tick = async ($: any) => {
  if (++undrawnTicks > MAX_UNDRAWN_TICKS) return stopTicker()
  await refresh($)
}

const startTicker = ($: any) => {
  if (ticker) return false
  undrawnTicks = 0
  ticker = $.clock.every(10000, () => tick($))
  return true
}

const stopTicker = () => {
  ticker?.cancel()
  ticker = null
}

const q = (v: unknown) =>
  `'${String(v ?? '').replace(/[\x00-\x1f\x7f]/g, '').replace(/'/g, "'\\''")}'`

async function refresh($: any) {
  if (inFlight) return
  inFlight = true
  let next: Stack
  try {
    const kit = `${$.plugin.root}/../..`
    const r = await $.process.run([`${kit}/agent-kit.sh`, 'status', '--all', '--json'])
    if (r.exitCode !== 0) {
      const line = (s: unknown) => String(s || '').split('\n').find((l: string) => l.trim())
      next = { error: line(r.stderr) ?? line(r.stdout) ?? `agent-kit status failed (exit ${r.exitCode})` }
    } else {
      const parsed = JSON.parse(r.stdout)
      if (!parsed || !Array.isArray(parsed.projects)) throw new Error('unexpected status output')
      const projects = parsed.projects
        .filter((p: unknown) => p && typeof p === 'object' && !Array.isArray(p))
        .map((p: any) => ({
          ...p,
          runs: (Array.isArray(p.runs) ? p.runs : []).filter(
            (r: unknown) => r && typeof r === 'object',
          ),
        }))
      next = { projects }
    }
  } catch (err) {
    next = { error: `agent-kit status: ${(err as Error).message.split('\n')[0]}` }
  } finally {
    inFlight = false
  }
  await update($, stack, () => next)
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'stack', description: 'Show the agent stack pane' })
    stopTicker()

    return next(e)
  })

  on('ui.close', async ($, e, next) => {
    const result = await next(e)
    if (e.id === PANE) stopTicker()

    return result
  })

  on('command.run', { command: 'stack' }, async $ => {
    await $.ui.open({ id: PANE, title: 'Agent stack' })
    startTicker($)
    await refresh($)

    return { text: 'Agent stack pane opened.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    undrawnTicks = 0
    if (startTicker($)) void refresh($)
    const { Box, Text, Button } = $.ui.resolve(e)
    const data = await read($, stack)
    const closed = await read($, collapsed)

    if (!data) return <Text dimColor>Loading...</Text>
    if ('error' in data) return <Text color="red">{data.error}</Text>
    if (data.projects.length === 0) return <Text dimColor>No projects.</Text>

    const toggle = (name: string) =>
      update($, collapsed, list =>
        list.includes(name) ? list.filter(n => n !== name) : [...list, name],
      )

    return (
      <Box flexDirection="column">
        {data.projects.map(p => {
          const isClosed = closed.includes(p.name)
          return (
            <Box key={p.name} flexDirection="column">
              <Button key={`p:${p.name}`} onPress={() => toggle(p.name)}>
                {isClosed ? '▸' : '▾'} {p.name}
              </Button>
              {!isClosed &&
                p.runs.map(r => (
                  <Box key={r.slug} flexDirection="column" paddingLeft={2}>
                    <Text>
                      {r.slug} {r.state} {r.steps_done}/{r.steps_total} {r.current_step ?? ''}
                    </Text>
                    {r.state !== 'running' && r.session_id && (
                      <Text dimColor>
                        cd {q(r.worktree)} && claude --resume {q(r.session_id)}
                      </Text>
                    )}
                  </Box>
                ))}
            </Box>
          )
        })}
      </Box>
    )
  })
}
