// Changing an agent on its picture. The service says what can be changed and writes the code; the page draws the forms.
import { filePath, get, of, send } from "./api"

/** A way out of a router. */
export type Way = { name: string; to: string; text?: string; test?: string }
export type Value = string | string[] | Way[]
export type EditField = {
  name: string
  label: string
  type: "line" | "text" | "code" | "choice" | "tools" | "ways"
  value: Value
  note: string
  required: boolean
  choices: [string, string][]
  when: Record<string, string> | null
  ask: "" | "test" | "about" // what each way out of a router needs
  words: "" | "prompt" | "code" // how a field of the state is named in its text
}
export type EditAction = {
  id: string
  label: string
  fields: EditField[]
  note: string
}
/** One field of what the nodes share. Its actions are those of the node called `at`. */
export type SharedField = {
  at: string
  name: string
  type: string
  note: string
  reads: string[]
  writes: string[]
  prompt: string // how a prompt names it; empty when nobody should
  code: string
}
export type Offers = {
  board: EditAction[]
  nodes: Record<string, EditAction[]>
  lines: Record<string, EditAction[]>
  joins: string[]
  file: string
  state: { fields: SharedField[]; unclear: string[] } | null
}
export type FileChange = {
  path: string
  version: string | null // null: a new file
  before: string
  after: string | null // null: the file goes
  becomes?: string | null
  saved?: string | null
}
export type Edited = { note: string; changes: FileChange[] }
export type Values = Record<string, Value>

/** What a person is about to change: the actions of the board, of one node or of one line, one of them chosen. */
export type Editing = {
  at: string // "" is the board
  action: string
  values: Values
  look?: boolean // everything is known: show the change at once
}

/** The fields to show, each with what it holds now. One name can stand for several fields, of which one is shown. */
export function shownFields(action: EditAction, values: Values) {
  const now: Values = {}
  const shown: (EditField & { now: Value })[] = []
  for (const field of action.fields) {
    const { when, name, choices, type } = field
    if (when && Object.entries(when).some(([k, v]) => now[k] !== v)) continue
    const typed = values[keyOf(field)] ?? values[name]
    const fits =
      typed !== undefined &&
      (type !== "choice" || choices.some(([value]) => value === typed))
    const first = type === "choice" ? (choices[0]?.[0] ?? "") : ""
    now[name] = fits ? typed : field.value.length ? field.value : first
    // A new router begins with one way to fill in.
    if (type === "ways" && !now[name].length)
      now[name] = [{ name: "", to: choices[0]?.[0] ?? "" }]
    if (type === "tools")
      now[name] = [...((fits ? typed : field.value) || [])] as string[]
    shown.push({ ...field, now: now[name] })
  }
  return { shown, now }
}

/** Under which name the page keeps what is typed, so the model of one provider is not the model of the next. */
export const keyOf = ({ name, when }: EditField) =>
  when ? `${name} ${JSON.stringify(when)}` : name

export const offersOf = (id: string) => get<Offers>(of(id, "/edits"))

const ask = (id: string, at: string, action: string, values: Values) => ({
  id,
  body: { at, action, values },
})
export const previewOf = (...args: Parameters<typeof ask>) => {
  const { id, body } = ask(...args)
  return send<Edited>("POST", of(id, "/edits"), body)
}
export const saveEdit = (
  edited: Edited,
  ...args: Parameters<typeof ask>
): Promise<Edited> => {
  const { id, body } = ask(...args)
  const versions = Object.fromEntries(
    edited.changes.map((c) => [c.path, c.version])
  )
  return send<Edited>("POST", of(id, "/edits"), { ...body, versions })
}

/** Puts the files back as they were. */
export async function takeBack(id: string, { changes }: Edited) {
  for (const { path, version, before, saved } of [...changes].reverse())
    if (saved === null)
      await send("PUT", filePath(id, path), { text: before, version: null })
    else if (version === null)
      await send("DELETE", filePath(id, path), { version: saved })
    else await send("PUT", filePath(id, path), { text: before, version: saved })
}

const WAY = " → " // between a node and one of its ways out

/** The nodes that a new or changed node comes after, as far as the form says. */
export function sourcesOf(offers: Offers, editing: Editing, now: Values) {
  const from = now.after ?? now.under ?? now.from
  if (from?.length) return ([from].flat() as string[]).map(nodeOf)
  if (editing.at.includes(WAY)) return [nodeOf(editing.at)]
  return leadTo(offers, editing.at)
}
const nodeOf = (place: string) => place.split(WAY)[0]
const leadTo = (offers: Offers, node: string) =>
  (
    [
      offers.nodes[node]
        ?.find((a) => a.id === "lines")
        ?.fields.find((f) => f.name === "from")?.value ?? [],
    ].flat() as string[]
  ).map(nodeOf)

/** What the nodes before return, by node, then all other fields of the state. A router returns nothing, so what came before it counts. */
export function wordsFrom(offers: Offers, sources: string[], itself = "") {
  const fields = (offers.state?.fields ?? []).filter((f) => f.prompt)
  const groups: { node: string; fields: SharedField[] }[] = []
  const seen = new Set([itself])
  const open = [...sources]
  while (open.length) {
    const node = open.shift()!
    if (seen.has(node)) continue
    seen.add(node)
    const mine = fields.filter((f) => f.writes.includes(node))
    if (mine.length) groups.push({ node, fields: mine })
    else open.push(...leadTo(offers, node))
  }
  const shown = new Set(groups.flatMap((g) => g.fields))
  return { groups, others: fields.filter((f) => !shown.has(f)) }
}
