export type StepState =
  "running" | "waiting" | "done" | "failed" | "stopped" | "refused"
export type RunState =
  "running" | "completed" | "failed" | "cancelled" | "input_required"

export type Change = {
  path: string
  new?: boolean
  added: number
  removed: number
  text: string | null
  cut?: number
}
export type Work = {
  command?: string
  output?: string
  output_cut?: boolean
  changes?: Change[]
  more?: number
}
export type Step = {
  id: string
  path: string
  name: string
  state: StepState
  started: number
  seconds?: number
  work?: Work
  since?: number // when it started, by the clock of this page
}
export type PlanEntry = { text: string; state: string }
export type Ask = {
  text: string
  step?: string
  choices: { name: string; kind?: string }[]
}
export type Where = { file: string; line: number }

export type Model = { id: string; name: string }
export type Agent = {
  id: string
  name: string
  description: string
  framework: string
  state: "ready" | "needs_key" | "failed"
  model: string | null
  models: string[]
  version: string
}
export type OtherRun = {
  agent: string
  task: string
  message: string
  state: string
  step: string | null
  started: number
  steps: Step[]
}

export type Tool = {
  name: string
  description: string
  args: {
    name: string
    type: string
    description: string
    default: string | null
  }[]
}
export type GraphNode = {
  id: string
  kind: string
  title?: string
  sub?: string
  file?: string
  line?: number
  from?: string
  source?: string
  asks?: boolean
  prompts?: { name: string; text: string }[]
  tools?: Tool[]
  graph?: Graph | null
}
export type GraphEdge = {
  from: string
  to: string
  conditional?: boolean
  label?: string
}
export type Graph = { nodes: GraphNode[]; edges: GraphEdge[] }
export type Crew = {
  process: string
  members: {
    role: string
    goal: string
    backstory: string
    model?: string
    tools: Tool[]
  }[]
  tasks: {
    name?: string
    description: string
    expected_output: string
    agent: number | null
    context: number[]
    named?: boolean
    tools: Tool[]
  }[]
}
export type Inside = {
  ok: boolean
  problem?: string
  where?: Where
  warnings?: string[]
  env: { name: string; set: boolean }[]
  models?: Model[]
  model?: string | null
  graph?: Graph
  crew?: Crew
  entry?: string
  input?: string
  output?: string
  input_setting?: string
  output_setting?: string
  packages: string[] | null
}
export type Kind = {
  name: string
  picture?: boolean
  file?: string
  code?: boolean
  input_label?: string
  output?: boolean
  settings?: { name: string; label: string; hint: string }[]
}
export type Starter = {
  id: string
  name: string
  blank: boolean
  choices: { id: string; name: string; asks: boolean }[]
}
export type PastRun = {
  id: string
  status: string
  started: number
  ended: number | null
  message: string
  output: string | null
  model: string | null
  usage: { input_tokens: number; output_tokens: number } | null
}
