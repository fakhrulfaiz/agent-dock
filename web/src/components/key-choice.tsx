import { useState } from "react"

import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import type { Key } from "@/lib/types"

const NEW = "+"

/** The other keys an agent can get for a variable: those named after it, and those an agent already gets for it. */
const othersFor = (variable: string, keys: Key[]) =>
  keys.filter(
    (k) =>
      k.name !== variable &&
      (k.name.startsWith(`${variable}_`) ||
        k.agents.some((a) => a.for.includes(variable)))
  )

/** Which of several keys an agent gets for a variable, such as one of another account. `value` is the name of the key, empty while a new one has none. */
export function KeyChoice(props: {
  variable: string
  keys: Key[]
  value: string
  disabled?: boolean
  onChange: (name: string) => void
}) {
  const { variable, value, onChange } = props
  const others = othersFor(variable, props.keys)
  const known = value === variable || others.some((k) => k.name === value)
  const [adding, setAdding] = useState(!known)
  const [label, setLabel] = useState("")
  const [taken] = useState(() => new Set(props.keys.map((k) => k.name)))
  const nameOf = (text: string) => {
    const end = text
      .toUpperCase()
      .replace(/[^A-Z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
    return end && `${variable}_${end}`
  }
  return (
    <div className="flex flex-wrap gap-2">
      <NativeSelect
        aria-label={`Key to use for ${variable}`}
        value={adding ? NEW : value}
        disabled={props.disabled}
        onChange={(e) => {
          const next = e.target.value
          setAdding(next === NEW)
          setLabel("")
          onChange(next === NEW ? "" : next)
        }}
      >
        <NativeSelectOption value={variable}>Shared key</NativeSelectOption>
        {others.map((k) => (
          <NativeSelectOption key={k.name} value={k.name}>
            {k.name.startsWith(`${variable}_`)
              ? k.name.slice(variable.length + 1)
              : k.name}
          </NativeSelectOption>
        ))}
        <NativeSelectOption value={NEW}>Another key…</NativeSelectOption>
      </NativeSelect>
      {adding && (
        <Input
          required
          maxLength={40}
          aria-label="Name of the new key"
          placeholder="Its name, such as Work"
          className="min-w-0 flex-1 basis-40"
          value={label}
          onChange={(e) => {
            const name = nameOf(e.target.value)
            const problem = !e.target.value.trim()
              ? ""
              : !name
                ? "Use letters or digits"
                : taken.has(name)
                  ? "There is already a key with this name"
                  : ""
            e.target.setCustomValidity(problem)
            setLabel(e.target.value)
            onChange(problem ? "" : name)
          }}
        />
      )}
    </div>
  )
}
