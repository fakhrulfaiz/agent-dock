// What a person fills in for a new agent. The service writes the files.
import { newId } from "./api"
import type { Starter } from "./types"

export const TOOLS = [
  ["current_time", "Current time"],
  ["calculator", "Calculator"],
  ["fetch_page", "Fetch a web page"],
] as const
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
  check: string // what must be right; empty when nothing checks it
  member: string // the key of who does it, so it follows a member that is moved or renamed
}
export type CandidateFolder = {
  path: string
  hint: string
}

/** Code at a Git address, before anything of it is installed or run. */
export type Looked = {
  looked: string // names it for the service
  address: string
  commit: string
  folder: string
  folders: (string | CandidateFolder)[] // those that look like an agent
  pages: string[] // folders with pages that are not brought
  files: { path: string; size: number }[]
  agent: {
    framework: string
    entry: string
    packages: string[]
    env: { name: string; set: boolean }[] // keys it gets
    may_need: string[] // keys that its example of a .env file names
    runs: string[] // commands it starts
  } | null
  problem: string | null
}
export const FOLDER = "folder" // not a starter: code that is already there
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
  values: Record<string, string> // of a template's fields; one that is not here is as the template has it
  ticked: string[] | null // tools of a template; null is as it has them
  check: string
  rounds: string // drafts of one answer, at most
  members: Member[]
  tasks: Job[]
  program: string
  folder: string
  source: string // a folder with code that is already there
  from: "folder" | "git" | "notebook" // where that code is
  stays: boolean // it is used where it is, and not copied
  repository: string // its Git address
  notebook: File | null // a Jupyter notebook of the person's own device
  looked: Looked | null // what was found there; a person saw it
  pages: string | null // the folder with the pages of its web app, which come along
  accept: boolean
  edits: boolean // it changes files in its folder without asking
  keyName: string // of its API key, when it is not the shared one
  account: string // of its program, when it is not the usual one
  withKey: boolean // a coding agent signs in with an API key, not as the person is signed in
}

export const idFrom = (name: string) =>
  name
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 63)
    .replace(/-+$/, "")

/** The path of something in a folder, as the computer of agent-dock writes it. */
export const inFolder = (folder: string, ...names: string[]) =>
  [folder, ...names].join(folder.includes("\\") ? "\\" : "/")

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
  check: "",
  member,
})

export function emptyAgent(starters: Starter[]): NewAgent {
  const member = newMember()
  const programs = starters.find((s) => s.form === "coding")?.choices ?? []
  const first = starters[0]?.providers[0]
  return {
    kind: starters[0]?.id ?? "",
    name: "",
    id: "",
    idTyped: false,
    description: "",
    provider: first?.id ?? "",
    model: first?.model ?? "",
    key: first?.key ?? "",
    address: "",
    prompt: "",
    tools: [],
    values: {},
    ticked: null,
    check: "",
    rounds: "3",
    members: [member],
    tasks: [newJob(member.key, "{message}")],
    program: programs[0]?.id ?? "",
    folder: "",
    source: "",
    from: "folder",
    stays: false,
    repository: "",
    notebook: null,
    looked: null,
    pages: null,
    accept: false,
    edits: false,
    keyName: "",
    account: "",
    withKey: false,
  }
}

/** The request that makes the agent: only what its kind needs. */
export const tokenOf = (form: NewAgent) =>
  `${form.id
    .toUpperCase()
    .replaceAll("-", "_")
    .replace(/^(?=\d)/, "A_")}_TOKEN`

export function requestOf(
  form: NewAgent,
  starter?: Starter,
  token = false // it has one, which was saved as a key
) {
  const { kind, id, name, description } = form
  if (kind === FOLDER)
    return form.from === "git"
      ? { id, name, looked: form.looked?.looked, pages: form.pages }
      : { id, name, path: form.source, stays: form.stays }
  const about = { kind, id, name, description }
  const { provider, model, key, address } = form
  const engine = { provider, model, key, address }
  if (starter?.form === "prompt")
    return {
      ...about,
      ...engine,
      prompt: form.prompt,
      tools: form.tools,
      ...(starter.folder && { folder: form.folder }),
      ...(starter.checks && { check: form.check, rounds: +form.rounds }),
    }
  if (starter?.form === "template") {
    const fields = Object.fromEntries(
      starter.fields.map(({ name, type, value }) => {
        const typed = form.values[name] ?? String(value)
        return [name, type === "number" ? Number(typed) : typed]
      })
    )
    return {
      ...about,
      ...engine,
      prompt: form.prompt,
      fields,
      ...(starter.tools && { tools: form.ticked ?? starter.tools }),
    }
  }
  if (starter?.form === "coding") {
    const { program, folder, accept, edits, withKey, keyName, account } = form
    return {
      ...about,
      program,
      folder,
      accept,
      edits,
      account,
      with_key: withKey,
      key_name: keyName,
    }
  }
  if (starter?.form === "address")
    return { ...about, url: address, token: token ? tokenOf(form) : "" }
  if (starter?.form !== "crew") return about
  return {
    ...about,
    ...engine,
    rounds: +form.rounds,
    members: form.members.map(({ role, goal, backstory, tools }) => ({
      role,
      goal,
      backstory,
      tools,
    })),
    tasks: form.tasks.map((task) => ({
      description: task.description,
      expected_output: task.expected,
      check: task.check,
      member: Math.max(
        0,
        form.members.findIndex((m) => m.key === task.member)
      ),
    })),
  }
}
