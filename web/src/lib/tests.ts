// Tests as a person types them: words with commas in between, numbers as text, and files that are not in the agent's folder yet.
import { inBase64 } from "./attachments"
import type { Case } from "./types"

/** The words a reply must have, as typed with commas in between. */
export const words = (text: string) =>
  text
    .split(",")
    .map((w) => w.trim())
    .filter(Boolean)

const LISTS = ["has", "lacks", "uses", "avoids"] as const
const LIMITS = ["seconds", "tokens", "dollars"] as const
type Lists = (typeof LISTS)[number]
type Numbers = (typeof LIMITS)[number] | "times" | "passes"

export type Typed = Record<Lists | Numbers | "returns" | "judge", string> & {
  message: string
  before?: string
  kept_back?: boolean
  practice?: string
  files?: (string | File)[]
}

export const typedOf = (c: Case): Typed => ({
  message: c.message,
  before: c.before,
  kept_back: c.kept_back,
  files: c.files,
  practice: c.practice,
  has: c.has.join(", "),
  lacks: c.lacks.join(", "),
  uses: (c.uses ?? []).join(", "),
  avoids: (c.avoids ?? []).join(", "),
  returns: c.returns ? JSON.stringify(c.returns) : "",
  seconds: String(c.within?.seconds ?? ""),
  tokens: String(c.within?.tokens ?? ""),
  dollars: String(c.within?.dollars ?? ""),
  judge: c.judge ?? "",
  times: String(c.times ?? ""),
  passes: String(c.passes ?? ""),
})

export const empty = () => typedOf({ message: "", has: [], lacks: [] })

/** How many of the checks behind "More checks" a test has. */
export const moreOf = (t: Typed) =>
  [
    t.uses,
    t.avoids,
    t.returns,
    LIMITS.some((name) => t[name]) ? "within" : "",
    t.judge,
    Number(t.times) > 1 ? t.times : "",
  ].filter((one) => one.trim()).length

const parsed = (text: string): unknown => {
  try {
    return JSON.parse(text)
  } catch {
    return text // the service says what is wrong with it
  }
}

/** As it is sent. Files go with it when they are new. */
export async function caseOf(t: Typed) {
  const limits = LIMITS.filter((name) => t[name].trim())
  const files = t.files?.map(async (f) =>
    f instanceof File ? { name: f.name, data: await inBase64(f) } : f
  )
  return {
    message: t.message,
    before: t.before,
    practice: t.practice,
    kept_back: t.kept_back ?? false,
    ...(files ? { files: await Promise.all(files) } : {}),
    ...Object.fromEntries(LISTS.map((name) => [name, words(t[name])])),
    returns: t.returns.trim() ? parsed(t.returns) : null,
    within: limits.length
      ? Object.fromEntries(limits.map((name) => [name, Number(t[name])]))
      : null,
    judge: t.judge,
    times: t.times.trim() ? Number(t.times) : null,
    passes: t.passes.trim() ? Number(t.passes) : null,
  }
}

/** A difference that is more likely than this without a reason can be chance. */
export const LIKELY = 0.05
export const TIMES = [1, 3, 5, 10, 20]

/** What running these tests on so many sides asks for, each at least so often. */
export function askedBy(tests: Case[], sides = 1, times = 1) {
  const count = (some: Case[]) =>
    some.reduce((sum, t) => sum + Math.max(t.times ?? 1, times), 0) * sides
  return { messages: count(tests), judged: count(tests.filter((t) => t.judge)) }
}
