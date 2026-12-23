// Objects that an agent takes and returns, as a person fills them in and reads them. The service checks them.
import { words } from "./tests"
import type { FormField } from "./types"

export type Typed = Record<string, string>
type Values = Record<string, unknown>

/** The object in a text, or null when it is something else. */
export function objectIn(text: string): Values | null {
  if (!text.trimStart().startsWith("{")) return null
  try {
    return JSON.parse(text) as Values
  } catch {
    return null
  }
}

/** A value for reading. A list of texts has one on each line. */
export function shown(value: unknown): string {
  if (typeof value === "string") return value
  if (typeof value === "boolean") return value ? "yes" : "no"
  if (Array.isArray(value) && value.every((v) => typeof v === "string"))
    return value.join("\n")
  return JSON.stringify(value, null, 2)
}

/** A message in one line, for lists and titles. */
export function lineOf(text: string): string {
  const values = objectIn(text)
  if (!values) return text
  return Object.entries(values)
    .map(
      ([name, value]) => `${name}: ${shown(value).replace(/\s*\n\s*/g, ", ")}`
    )
    .join(", ")
}

const asJson = (value: unknown) => JSON.stringify(value, null, 2)

function typedAs({ kind, choices }: FormField, value: unknown): string | null {
  if (value === undefined) return ""
  const isText = typeof value === "string"
  switch (kind) {
    case "text":
      return isText ? value : null
    case "number":
    case "whole number":
      return typeof value === "number" || isText ? String(value) : null
    case "yes or no":
      return typeof value === "boolean" ? (value ? "yes" : "no") : null
    case "choice": {
      const at = choices.indexOf(value)
      return at < 0 ? null : String(at)
    }
    case "list":
      return Array.isArray(value) &&
        value.every((v) => typeof v === "string" && v && !/^\s*\[|\n/.test(v))
        ? value.join("\n")
        : asJson(value)
    default:
      return isText ? value : asJson(value)
  }
}

/** What the fields hold for this text. Null when the fields cannot show all of it, so that it stays JSON. */
export function typedOf(fields: FormField[], text: string): Typed | null {
  if (!text.trim()) return {}
  const values = objectIn(text)
  if (
    !values ||
    Object.keys(values).some((k) => !fields.some((f) => f.name === k))
  )
    return null
  const typed: Typed = {}
  for (const field of fields) {
    const one = typedAs(field, values[field.name])
    if (one === null) return null
    typed[field.name] = one
  }
  return typed
}

function valueOf({ kind, choices }: FormField, typed: string): unknown {
  switch (kind) {
    case "text":
      return typed
    case "number":
    case "whole number":
      return Number.isFinite(Number(typed)) ? Number(typed) : typed
    case "yes or no":
      return typed === "yes"
    case "choice":
      return choices[Number(typed)]
    case "list":
      if (!typed.trimStart().startsWith("["))
        return typed.split("\n").filter((line) => line.trim())
  }
  try {
    return JSON.parse(typed)
  } catch {
    return typed // the service says what is wrong with it
  }
}

/** The text to send. Fields that are empty are left out. */
export function textOf(fields: FormField[], typed: Typed): string {
  const filled = fields.filter((f) => typed[f.name]?.trim())
  if (!filled.length) return ""
  return JSON.stringify(
    Object.fromEntries(filled.map((f) => [f.name, valueOf(f, typed[f.name])]))
  )
}

/** A field as it is changed in the settings. */
export type Row = {
  name: string
  kind: string
  optional: boolean
  choices: string
}
export const rowsOf = (fields: FormField[]): Row[] =>
  fields.map(({ name, kind, optional, choices }) => ({
    name,
    kind,
    optional,
    choices: choices.join(", "),
  }))
/** As in agent.yaml. */
export function yamlOf(rows: Row[]) {
  const names = rows.map((r) => r.name.trim())
  const twice = names.find((name, i) => names.indexOf(name) !== i)
  if (twice) throw new Error(`Two fields are called ${twice}`)
  return Object.fromEntries(
    rows.map((r, i) => [
      names[i],
      r.kind === "choice"
        ? words(r.choices)
        : (r.optional ? "optional " : "") + r.kind,
    ])
  )
}
