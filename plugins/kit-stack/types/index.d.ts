export type Run = {
  slug: string
  state: string
  steps_done: number
  steps_total: number
  current_step: string | null
  session_id: string | null
  worktree: string
}
export type Project = { name: string; runs: Run[] }
export type Stack = { projects: Project[] } | { error: string }

declare module 'claude-code' {
  interface PluginState {
    'kit-stack': { collapsed: Shaped<string[]>; stack: Shaped<Stack | null> }
  }
}
