// The fields of the state beside a prompt or code, to drag or press into it.
import { useState } from "react"

import { Input } from "@/components/ui/input"
import type { SharedField, wordsFrom } from "@/lib/edits"

export type Words = ReturnType<typeof wordsFrom> & {
  nameOf: (node: string) => string
}
const MANY = 12

export function StateWords(props: {
  words: Words
  as: "prompt" | "code"
  onPick: (text: string) => void
}) {
  const { words, as, onPick } = props
  const [search, setSearch] = useState("")
  const count =
    words.others.length +
    words.groups.reduce((sum, g) => sum + g.fields.length, 0)
  if (!count) return null
  const fits = (f: SharedField) =>
    f.name.toLowerCase().includes(search.trim().toLowerCase())
  const rows = [
    ...words.groups.map((g) => ({
      label: `From ${words.nameOf(g.node)}`,
      fields: g.fields.filter(fits),
    })),
    { label: "State", fields: words.others.filter(fits) },
  ].filter((row) => row.fields.length)
  return (
    <div className="grid gap-1.5">
      {count > MANY && (
        <Input
          type="search"
          aria-label="Search the state"
          placeholder="Search the state"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      )}
      <div className="grid gap-3">
        {rows.map((row) => (
          <div
            key={row.label}
            role="group"
            aria-label={row.label}
            className="flex flex-col items-start gap-1"
          >
            <span className="text-xs font-medium text-muted-foreground">
              {row.label}
            </span>
            {row.fields.map((f) => (
              <button
                key={f.at}
                type="button"
                draggable
                title={`${f[as]}, ${f.type}. Drag it into the text, or press it`}
                className="min-h-6 cursor-grab rounded-md bg-accent px-2 font-mono text-xs text-accent-foreground outline-none hover:bg-strong hover:text-white focus-visible:ring-2 focus-visible:ring-ring active:cursor-grabbing"
                onDragStart={(e) => {
                  e.dataTransfer.setData("text/plain", f[as])
                  e.dataTransfer.effectAllowed = "copy"
                }}
                onClick={() => onPick(f[as])}
              >
                {f.name === "messages" && as === "prompt"
                  ? "last_message"
                  : f.name}
              </button>
            ))}
          </div>
        ))}
      </div>
    </div>
  )
}
