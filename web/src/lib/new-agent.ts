// What a person fills in for a new agent. The service writes the files.
import { newId } from "./api"
import type { Starter } from "./types"

export const TOOLS = [
  ["current_time", "Current time"],
  ["calculator", "Calculator"],
  ["fetch_page", "Fetch a web page"],
] as const
export const PROVIDERS: Record<
  string,
  { name: string; model: string; key: string }
> = {
  deepseek: {
    name: "DeepSeek",
    model: "deepseek-chat",
    key: "DEEPSEEK_API_KEY",
  },
  openai: { name: "OpenAI", model: "gpt-4o-mini", key: "OPENAI_API_KEY" },
  compatible: { name: "OpenAI-compatible", model: "", key: "" },
}

export type Member = {
  key: string
  role: string
  goal: string
  backstory: string
  tools: string[]
}
export type Job = {
  key: string
  description: string
  expected: string
  member: string // the key of who does it, so it follows a member that is moved or renamed
}
export type NewAgent = {
  kind: string
  name: string
  id: string
  idTyped: boolean
  description: string
  provider: string
  model: string
  key: string
  address: string
  prompt: string
  tools: string[]
  members: Member[]
  tasks: Job[]
  program: string
  folder: string
  accept: boolean
}

export const idFrom = (name: string) =>
  name
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 63)
    .replace(/-+$/, "")

export const newMember = (): Member => ({
  key: newId(),
  role: "",
  goal: "",
  backstory: "",
  tools: [],
})
export const newJob = (member: string, description = ""): Job => ({
  key: newId(),
  description,
  expected: "",
  member,
})

export function emptyAgent(starters: Starter[]): NewAgent {
  const member = newMember()
  const programs = starters.find((s) => s.id === "coding")?.choices ?? []
  return {
    kind: starters[0]?.id ?? "",
    name: "",
    id: "",
    idTyped: false,
    description: "",
    provider: "deepseek",
    model: PROVIDERS.deepseek.model,
    key: PROVIDERS.deepseek.key,
    address: "",
    prompt: "",
    tools: [],
    members: [member],
    tasks: [newJob(member.key, "{message}")],
    program: programs[0]?.id ?? "",
    folder: "",
    accept: false,
  }
}

/** The request that makes the agent: only what its kind needs. */
export function requestOf(form: NewAgent) {
  const { kind, id, name, description } = form
  const about = { kind, id, name, description }
  const { provider, model, key, address } = form
  const engine = { provider, model, key, address }
  if (kind === "chat")
    return { ...about, ...engine, prompt: form.prompt, tools: form.tools }
  if (kind === "coding") {
    const { program, folder, accept } = form
    return { ...about, program, folder, accept }
  }
  if (kind !== "crew") return about
  return {
    ...about,
    ...engine,
    members: form.members.map(({ role, goal, backstory, tools }) => ({
      role,
      goal,
      backstory,
      tools,
    })),
    tasks: form.tasks.map((task) => ({
      description: task.description,
      expected_output: task.expected,
      member: Math.max(
        0,
        form.members.findIndex((m) => m.key === task.member)
      ),
    })),
  }
}
