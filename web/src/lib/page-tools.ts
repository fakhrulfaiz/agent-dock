// `page_tools` of agent.yaml, as they are changed in the settings.
import { rowsOf, yamlOf, type Row } from "./objects"
import type { Inside } from "./types"

/** `schema`: what it takes, when the page cannot show that as fields. It stays as it is. */
export type PageTool = {
  name: string
  about: string
  rows: Row[]
  schema: Record<string, unknown> | null
}

export const pageToolsOf = (inside: Inside): PageTool[] =>
  inside.page_tools.map(({ name, about, fields, schema }) => ({
    name,
    about,
    rows: rowsOf(fields),
    schema,
  }))

/** As in agent.yaml. */
export function pageToolsYaml(tools: PageTool[]) {
  const names = tools.map((t) => t.name.trim())
  const twice = names.find((name, i) => names.indexOf(name) !== i)
  if (twice) throw new Error(`Two tools of the page are called ${twice}`)
  return Object.fromEntries(
    tools.map(({ about, rows, schema }, i) => [
      names[i],
      {
        about: about.trim(),
        ...(schema || rows.length ? { takes: schema ?? yamlOf(rows) } : {}),
      },
    ])
  )
}
