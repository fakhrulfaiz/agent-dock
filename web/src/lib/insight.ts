// What agent-dock knows about the code of an agent, for the editor.
import { dock, type Pinned } from "./dock"
import type { Known, Mark, Spot } from "./editor"
import type { Offers } from "./edits"
import { languageOf } from "./colours"
import { go, linkTo } from "./route"
import type { Graph, Inside } from "./types"

/** Every node with its path on the picture, those of graphs inside it too. */
const nodesOf = (graph: Graph | null | undefined, before = "") =>
  (graph?.nodes ?? []).flatMap(
    (node): { path: string; node: typeof node }[] => {
      const path = before + node.id
      return [{ path, node }, ...nodesOf(node.graph, `${path}:`)]
    }
  )

/** The nodes whose code is in this file. */
export function spotsOf(
  id: string,
  path: string,
  inside?: Inside | null
): Spot[] {
  const found = new Map<number, Spot>()
  for (const { path: at, node } of nodesOf(inside?.graph))
    if (node.file === path && node.line && !found.has(node.line))
      found.set(node.line, {
        line: node.line,
        name: node.title ?? node.id,
        open: () => {
          dock.boards.set(id, { ...dock.boards.get(id), picked: at })
          go(linkTo(id, "graph"))
        },
      })
  return [...found.values()]
}

/** Why it does not load, and where the run that is open failed. */
export function marksOf(
  path: string,
  inside?: Inside | null,
  pinned?: Pinned
): Mark[] {
  const marks: Mark[] = []
  if (inside?.ok === false && inside.where?.file === path)
    marks.push({
      line: inside.where.line,
      words: inside.problem ?? "It does not load",
    })
  if (pinned?.where?.file === path && pinned.problem)
    marks.push({ line: pinned.where.line, words: pinned.problem })
  return marks
}

export const knownOf = (
  inside?: Inside | null,
  offers?: Offers | null
): Known => ({
  fields: (offers?.state?.fields ?? []).map((field) => field.name),
  nodes: (inside?.graph?.nodes ?? [])
    .map((node) => node.id)
    .filter((name) => !name.startsWith("__")),
})

const MOST = 60 // lines that are put into the request

/** Opens the coding agent with these lines. A person says what about them, and sends it. */
export function askAbout(
  id: string,
  path: string,
  from: number,
  to: number,
  text: string
) {
  const where = from === to ? `line ${from}` : `lines ${from} to ${to}`
  const fence = text.includes("```") ? "~~~" : "```"
  const code =
    to - from < MOST ? `:\n${fence}${languageOf(path)}\n${text}\n${fence}` : "."
  dock.begin(id, `About ${path}, ${where}${code}\n`)
}
