// A new key, before or after an agent asks for it.
import { useState } from "react"

import { Card, Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input, SecretInput } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { messageOf, send } from "@/lib/api"
import type { Key, Maker } from "@/lib/types"

const OTHER = ""
const NAME = /^[A-Za-z_][A-Za-z0-9_]*$/

export function AddKey(props: {
  keys: Key[]
  makers: Maker[]
  onAdded: (name: string) => Promise<void>
  onClose: () => void
  closeLabel?: string
}) {
  const { keys, makers } = props
  const isSet = (name: string) => keys.some((k) => k.name === name && k.from)
  /** The usual name, or one for another account when that is taken. */
  const nameFor = (maker?: Maker) =>
    !maker ? "" : isSet(maker.variable) ? `${maker.variable}_` : maker.variable
  const [id, setId] = useState(makers[0]?.id ?? OTHER)
  const maker = makers.find((m) => m.id === id)
  const [name, setName] = useState(nameFor(maker))
  const [value, setValue] = useState("")
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  const wrong = !name
    ? ""
    : isSet(name)
      ? "There is already a key with this name"
      : !NAME.test(name)
        ? "Use letters, digits and _ only"
        : name.endsWith("_")
          ? "Add a word at the end, such as WORK"
          : ""
  return (
    <Card title="Add a key">
      <form
        autoComplete="off"
        className="grid gap-4"
        onSubmit={async (e) => {
          e.preventDefault()
          if (wrong) return
          setBusy(true)
          setProblem("")
          try {
            await send("PUT", `/keys/${encodeURIComponent(name)}`, { value })
            await props.onAdded(name)
          } catch (error) {
            setProblem(messageOf(error))
            setBusy(false)
          }
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="For">
            {(field) => (
              <NativeSelect
                id={field}
                className="w-full"
                autoFocus
                value={id}
                onChange={(e) => {
                  const next = e.target.value
                  setId(next)
                  setName(nameFor(makers.find((m) => m.id === next)))
                }}
              >
                {makers.map((m) => (
                  <NativeSelectOption key={m.id} value={m.id}>
                    {m.name}
                  </NativeSelectOption>
                ))}
                <NativeSelectOption value={OTHER}>
                  Something else
                </NativeSelectOption>
              </NativeSelect>
            )}
          </Field>
          <Field
            label="Name"
            error={wrong && !name.endsWith("_") ? wrong : undefined}
            note={
              name.endsWith("_")
                ? wrong
                : maker && isSet(maker.variable)
                  ? `You have ${maker.variable} already. This one is for another account.`
                  : "Agents ask for the key by this name"
            }
          >
            {(field, describedBy) => (
              <Input
                id={field}
                required
                maxLength={80}
                spellCheck={false}
                aria-invalid={!!wrong && !name.endsWith("_")}
                aria-describedby={describedBy}
                placeholder="Such as GITHUB_TOKEN"
                className="font-mono text-xs"
                value={name}
                onChange={(e) =>
                  setName(e.target.value.toUpperCase().replace(/[\s-]/g, "_"))
                }
              />
            )}
          </Field>
        </div>
        <Field label="Key">
          {(field) => (
            <div className="flex flex-wrap items-center gap-3">
              <SecretInput
                id={field}
                required
                placeholder="Paste the key"
                className="min-w-0 flex-1 basis-56 font-mono text-xs"
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
              {maker && (
                <a
                  href={maker.page}
                  target="_blank"
                  rel="noreferrer"
                  className="text-sm text-primary underline underline-offset-3"
                >
                  Get a key from {maker.name}
                </a>
              )}
            </div>
          )}
        </Field>
        <Problem>{problem}</Problem>
        <div className="flex gap-2">
          <Button
            type="submit"
            disabled={busy || !name || !!wrong || !value.trim()}
          >
            {busy ? "Saving…" : "Save key"}
          </Button>
          <Button variant="ghost" disabled={busy} onClick={props.onClose}>
            {props.closeLabel ?? "Cancel"}
          </Button>
        </div>
      </form>
    </Card>
  )
}
