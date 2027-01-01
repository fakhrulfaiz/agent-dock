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
  said?: string // by a subagent, whose step this is
}
/** What one can type after a slash. */
export type Command = { name: string; about: string; hint: string }
export type Step = {
  id: string
  path: string
  name: string
  state: StepState
  started: number
  seconds?: number
  work?: Work
  about?: string // what tells it from others side by side
  parent?: string // the step it is inside of
  again?: boolean // whether a run can begin with it; without a word, when it is inside of none
  tries?: string[] // why earlier tries failed
  got?: string // what went in, unless agent.yaml says no
  gave?: string // and what came out
  since?: number // when it started, by the clock of this page
  at?: number // how many characters of the reply were there before it, when that is known
}
/** A step of a run, or a call of a model or a tool in one. */
export type TraceItem = Omit<Step, "path" | "got" | "gave"> & {
  path?: string
  kind: "step" | "model" | "tool"
  usage?: Usage
  cost?: { amount: number; currency: string }
}
export type TraceOutline = {
  run: string
  live: boolean
  state: boolean // whether something is known of the state
  items: (TraceItem & { has: string[] })[]
}
export type TraceMessage = {
  role: string
  text: string
  name?: string
  calls?: { name: string; arguments: unknown }[]
  skipped?: number // that many were left out here
}
export type TraceSide = string | TraceMessage[]
/** One with all that went in and out. */
export type TraceWhole = TraceItem & {
  got?: TraceSide
  gave?: TraceSide
  state_before?: Record<string, unknown>
  state_after?: StateAfter | null
}
/** The state of a graph after a step, or at the end of a run. */
export type StateAfter = {
  values: Record<string, unknown>
  changed: Record<string, number | null> // how much came at the end of a list; null: a new value
  cut?: boolean
}
export type PlanEntry = { text: string; state: string }
export type Ask = {
  text: string
  title?: string // these three from coding agents: what they want to do
  command?: string
  paths?: string[]
  step?: string
  paused?: boolean // nobody asked: the run waits at a step where a person wanted that
  choices: { name: string; kind?: string | null; about?: string }[]
  many?: boolean // several can be chosen
  own?: boolean // or something else can be written
  plan?: string // it wants to do this, in Markdown
}
export type Where = { file: string; line: number }

/** Set up of a new agent, which a coding agent repairs when it does not load. */
export type SetUpJob = {
  doing: "loading" | "repairing" | null
  round: number
  most: number
  end: "ready" | "repaired" | "failed" | "stopped" | null
  why: string
  problem: string
  where: Where | null
  files: string[] // that the coding agent changed, in its copy
  cost: number | null // US dollars, when known
  conversation: string // of the latest try, in Ask
  by: string // the coding agent and its model
  left?: string[] // what only the person can give, as the coding agent says
  ai?: { from: string[]; to: string[] } | null // it asks other makers' models now
  whole: boolean // also what is big to download
  choice?: { setting: "input" | "output"; fields: string[] } | null // what only a person can say
  did?: string[] // what was repaired without a coding agent
}

/** `values`: repair it also when it only lacks values, with the key `use` for its model. */
export type SetUpHow = {
  repair?: boolean
  whole?: boolean
  values?: boolean
  use?: string
}

export type FormField = {
  name: string
  kind: string // text, number, whole number, yes or no, list, object, choice or json
  optional: boolean
  choices: unknown[]
  note: string
}

export type Model = { id: string; name: string }
export type Agent = {
  id: string
  name: string
  description: string
  framework: string
  icon: string
  linked: string | null // the folder with its code, when that stays where the person has it
  state: "ready" | "needs_key" | "failed" | "new" // new: nothing of it runs before a person sets it up
  model: string | null
  models: string[]
  takes: string[] // the fields of the JSON it takes; none when it takes text
  fields: FormField[] // the same, for a form
  returns: string[] // the fields of the JSON it returns
  files: { any: boolean; text: boolean; types: string[] } | null // which it takes
  version: string
  warning: string | null // a limit that is reached, or nearly
  app: "pages" | "api" | null // its web app, while it runs
  account: { program: string; account: string; signed_in: boolean } | null // of the person, when it uses one
}
export type OtherRun = {
  agent: string
  task: string
  context: string
  message: string
  state: string
  step: string | null
  started: number
  steps: Step[]
}

/** A question that keeps an agent from other work until it is answered or stopped. */
export type OpenQuestion = {
  agent: string
  task: string
  context: string
  question: string
  message: string
  started: number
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
  servers?: CodeServer[] // that its code names, when it stands for the tools of MCP servers
}
/** An MCP server in the code of an agent. */
export type CodeServer = {
  name: string
  place?: string // file:line
  command?: string
  url?: string
  missing?: string // a program that is not on this computer
  needs?: { name: string; set: boolean }[] // variables and headers
}
export type GraphNode = {
  id: string
  kind: string
  title?: string
  sub?: string
  model?: string
  file?: string
  line?: number
  from?: string
  source?: string
  asks?: boolean
  decides?: boolean // it chooses what comes next
  chooses?: boolean // and does nothing else
  takes?: StateField[] // of the state, when it can run alone
  about?: string
  prompts?: { name: string; text: string }[]
  tools?: Tool[]
  graph?: Graph | null
  of?: string // a router: the node that it decides after
}
/** A field of the state of a graph. The type is in the words of the code, or `messages`. */
export type StateField = { name: string; type: string }
export type GraphEdge = {
  from: string
  to: string
  conditional?: boolean
  label?: string
  by?: string // the router that chooses it
}
export type Graph = {
  nodes: GraphNode[]
  routers?: GraphNode[] // functions of conditional edges, which stand between a node and where they lead
  edges: GraphEdge[]
  several?: boolean // each node is a graph that the node around them runs, in an order that is not known
}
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
export type Waits = {
  packages: { name: string; size: number }[]
  models: string[]
  size: number // of the packages, in bytes
}

export type Inside = {
  ok: boolean
  abilities?: string[] // what its process can do; missing when it does not load
  waits?: Waits // big downloads that are not there yet; stand-ins took their place
  checking?: boolean // kept from before; the service looks again behind it
  problem?: string
  needs?: string[] // it could not load for want of these values
  detail?: string // and what it said then
  where?: Where
  warnings?: string[]
  env: { name: string; key: string; set: boolean }[] // `key`: the name of the key it gets
  connection: { id: string; variable: string; key: string } | null // its model is asked through agent-dock
  swap?: {
    to: string | Record<string, string>
    held: string[] // keys it does not need any more
    seen: string[] // the models its code has asked
  } | null // others answer than the models in its code
  code_model?: string | null // `model` of agent.yaml, which its code gets
  answering_model?: string | null // the model that answers when swapped
  data?: boolean // whether it has something that it answers from
  runs_in: string | null // one of the places; null is this computer as you are
  network: string[] | null // the addresses it may reach from there; null is all of the internet, and with a fence none that is listed
  shows: { state: string[]; tools: string[]; reasoning: boolean } // what a web page may see
  page_tools: {
    name: string
    about: string
    fields: FormField[]
    schema: Record<string, unknown> | null // what it takes, when the fields do not say all of it
  }[]
  missing: string[] // keys without a value, those of its MCP servers too
  models?: Model[]
  model?: string | null
  commands?: Command[]
  efforts?: Model[] // how hard it thinks
  effort?: string | null
  plans?: boolean // whether it can plan first
  graph?: Graph
  more?: { name: string; type: string }[] // what a run can begin with beside the message
  crew?: Crew
  entry?: string
  input?: string
  output?: string
  input_setting?: string
  output_setting?: string
  packages: string[] | null
  limits: Limits
  record: boolean
  memory?:
    | boolean
    | string
    | { backend?: string; url?: string; namespace?: string; token?: string }
  check: AnswerCheck | null // of each answer before the person gets it
  judge: Judge | null
  accepts: string[] // types of files, such as image/*
  takes: FormFields
  returns: FormFields
  page_state: FormFields // the values that a web page may change
}
/** As in agent.yaml: the fields of a test, and how many answers there may be. */
export type AnswerCheck = {
  judge?: string
  rounds: number
  [more: string]: unknown
}
/** `short`: the page can change them. Else they are a JSON Schema in agent.yaml. */
type FormFields = { fields: FormField[]; short: boolean }
/** `null`: nothing is said, so the usual one holds. 0: no limit. */
type Most = {
  minutes: number | null
  tokens: number | null
  money: number | null // US dollars for one month
  at_once: number | null // messages it works on at the same time
  waiting: number | null // messages that may wait for their turn
}
export type Limits = Most & {
  usual: Most
  used: number // tokens today
  paid: number // US dollars this month
  checked: "call" | "message" | "never" | null // when the tokens are compared with the limit; null: it does not load, so nobody knows
}
export type Kind = {
  name: string
  picture?: boolean
  harness?: boolean // its parts are shown as cards
  file?: string
  code?: boolean
  icon?: string
  edits?: boolean // on its picture
  sees?: string[] // types of files that its model can be shown
  state?: boolean // it has values with names that a web page can be shown
  again?: boolean // a run can go on from one of its steps
  here?: boolean // it can have a place, a model and tools of ours; false when it runs somewhere else
  connects?: boolean // its model can be asked through agent-dock
  asks_note?: string // how its code asks other agents
  tools_note?: string // how its code gets the tools of MCP servers
  input_label?: string
  output?: boolean
  settings?: {
    name: string
    label: string
    hint: string
    choices: { id: string; name: string }[]
    folder: boolean
  }[]
}
/** A provider whose key agent-dock can keep to itself. */
export type Provider = { id: string; name: string; variable: string }
/** Who gives out a key, and its usual name. */
export type Maker = {
  id: string
  name: string
  variable: string
  page: string
  models: boolean
}
export type Key = {
  name: string
  maker: string | null
  from: "page" | "start" | null
  agents: { id: string; name: string; for: string[] }[] // `for`: the variables that get it
}
/** A key with a value for one agent, which others may use too. */
export type OwnKey = {
  name: string
  maker: string | null // whose key it is, as for Key
  agent: { id: string; name: string }
  users: { id: string; name: string }[]
}
/** A coding agent that may be on the computer of the service. */
export type Program = {
  id: string
  name: string
  missing: string[] // what has to be installed first
  key: string // the variable of its API key, or empty
  key_from: "page" | "start" | null
  key_page: string
  account: string // the program a person signs in to
  sign_in: string // a command for a terminal, or empty
  signed_in: boolean | null // to the usual account; null when nobody can tell
  accounts: string[] // others the person signed in to
  finished: boolean | null // whether the last sign-in started here worked
  signing_in: string | null // the account somebody signs in to now; empty for the usual one
  sign_in_as: string | null // the command for another account, with ACCOUNT for its name
  can_install: boolean
  install?: string // shell command when not installed from npm
}
/** A field of a template: it names a constant of the code, which begins as `value`. */
export type TemplateField = {
  name: string
  label: string
  type: "text" | "number"
  value: string | number
  least?: number
  most?: number
}
export type Starter = {
  id: string
  name: string
  blank: boolean
  about: string
  icon: string
  group: string // the framework
  form: "prompt" | "crew" | "coding" | "address" | "template" | ""
  architecture: string // the way the agent works, by its usual name; empty when the form is not one of them
  picture: [string, string][] // of an architecture: the lines of its graph
  prompt: string // what a template has as its prompt
  fields: TemplateField[] // of a template
  folder: boolean // its form asks for the folder it works in
  tools: string[] | null // ticked at first in a template's form; null when it takes none
  checks: boolean // it can check its answers and write them again
  providers: { id: string; name: string; model: string; key: string }[]
  choices: { id: string; name: string; asks: boolean }[]
}
/** What a run of a coding agent cost, and how full its conversation is. Each only when its program says so. */
export type Spent = {
  cost: { amount: number; currency: string } | null
  context: { used: number; size: number } | null
}
/** A message kept as a test. `before`: what was said earlier in its conversation. */
export type Case = {
  message: string
  has: string[]
  lacks: string[]
  before?: string
  files?: string[] // paths in the agent's folder
  practice?: string // the file with the answers for a run that asks nobody
  uses?: string[] // steps or tools that must run
  avoids?: string[] // and those that must not
  returns?: Record<string, unknown> // fields that the object must have
  within?: { seconds?: number; tokens?: number; dollars?: number }
  judge?: string // what a good reply does, for a model to decide
  times?: number // it is sent; once without it
  passes?: number // of them must pass; all without it
  kept_back?: boolean // no coding agent hears of it
}
/** The model that judges replies. `missing`: the name of its key, when that is not set. */
export type Judge = { provider: string; model: string; missing: string | null }
/** A message that was sent once. */
export type TrialTry = Case & {
  state: string
  output: string
  where: Where | null
  usage: Usage | null
  cost: { amount: number; currency: string } | null
  seconds: number | null
  held: string[] // tools that ask first, so they were left out
  given: RunFile[]
  steps: Step[]
  passed: boolean | null // null: not over yet
  why: string | null // why it did not pass
  also: string[] // what else was wrong
  judged: { good: boolean; reason: string; model: string } | null
  practiced: boolean // with the answers that were kept
  played: { used: number; of: number } | null // of these
}
/** What a model or a tool answers in a practice run. */
export type KeptAnswer = {
  kind: "model" | "tool"
  name: string
  after?: string // the message that the model answered, shortened
  got?: string // what went into the tool
  gave: string | { text?: string; calls?: ToolCall[] }
  failed?: boolean
  usage?: Usage
  like?: string[]
  json?: boolean
}
export type ToolCall = { name: string; arguments?: unknown }
/** A test, with the try that says most. */
export type TrialResult = TrialTry & {
  good: number // tries that passed
  tries: TrialTry[] // all of them, when there is more than one
}
/** The agent with another version or model. */
export type Side = {
  version: number | null
  changed: boolean // with the change that is not saved
  model: string | null
  unchecked?: boolean // without the check of its answers
  agent?: { id: string; name: string } | null // another one, which gets the same tests
}
export type TrialSide = Side & {
  passed: number
  of: number
  good: number // tries that passed
  tries: number
  // Of all tries together. Null: not known for one of them.
  seconds: number | null
  tokens: number | null
  requests?: number | null // to the model, when they pass through agent-dock
  cost: { amount: number; currency: string } | null
  results: TrialResult[]
}
/** The latest try of an agent. */
export type Trial = {
  running: boolean
  changed: boolean // with a change that is not saved
  tests: boolean
  version: number | null
  run: string | null
  messages: number // it sends in all
  sent: number // and those that are over
  results: TrialResult[]
  sides: TrialSide[] | null // two, when it compares
  chance: number | null // how likely they differ this much without a reason
}
export type PastRun = {
  version: number | null // of the agent
  id: string
  context: string
  where: Where | null
  status: string
  started: number
  ended: number | null
  message: string
  output: string | null
  model: string | null
  usage: Usage | null
  spent: Spent | null
  caller: Caller | null // another agent sent the message
  origin: Origin | null // it ran the rest of an earlier run again, or one node alone
  files: Omit<RunFile, "run">[]
}
/** A file that came with a message or that the agent gave. */
export type RunFile = {
  run: string
  id: string
  name: string
  type: string
  size: number
  by: "person" | "agent" | "code" // code: it wrote the file in its folder, and gave it to nobody
}
export type Origin = {
  run?: string // none, when a person gave all of the state
  context?: string
  step?: string
  only?: string // the one node that ran
  changed?: string[] // fields of the state: it went on after that step, with these changed
}
export type Caller = {
  agent: string
  name: string
  context: string
  run: string
}
export type RecentRun = PastRun & { agent: string }
/** A run with all that is kept of it. */
export type WholeRun = PastRun & {
  task: string
  steps: Step[]
  ask: Ask | null
  practice?: boolean // it can be played again with the same answers
}
export type Usage = {
  input_tokens: number // all that was read, also what was read again
  output_tokens: number
  cached_tokens?: number // the part of the input that was read again, at a lower price
}
