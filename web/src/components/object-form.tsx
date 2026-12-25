// Fields instead of JSON: to fill in what an agent takes, to read what it was given or returned, and to say which fields it has.
import { PlusIcon, XIcon } from "lucide-react"
import { useState } from "react"

import { Check, Field } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import {
  objectIn,
  shown,
  textOf,
  typedOf,
  type Row,
  type Typed,
} from "@/lib/objects"
import type { FormField } from "@/lib/types"
import { cn } from "@/lib/utils"

/** The fields of an object. The text outside stays JSON, as it is sent. */
export function ObjectForm(props: {
  fields: FormField[]
  value: string
  onChange: (text: string) => void
  label?: string // of the whole as JSON
  partly?: boolean // any of the fields may be left out
}) {
  const { value, onChange, label = "Message as JSON", partly } = props
  const fields = partly
    ? props.fields.map((f) => ({ ...f, optional: true }))
    : props.fields
  // What is typed is kept as it is, so that "3." does not become "3" under the hands of the person.
  const [own, setOwn] = useState<{ text: string; typed: Typed } | null>(null)
  const [json, setJson] = useState(false)
  const typed = own?.text === value ? own.typed : typedOf(fields, value)
  const set = (name: string, text: string) => {
    const next = { ...typed, [name]: text }
    const all = textOf(fields, next)
    setOwn({ text: all, typed: next })
    onChange(all)
  }
  const other = (
    <button
      type="button"
      className="justify-self-start text-xs text-muted-foreground underline underline-offset-3 hover:text-foreground disabled:no-underline"
      disabled={!typed}
      onClick={() => setJson(!json)}
    >
      {!typed
        ? "The fields cannot show this"
        : json
          ? "Fill in fields"
          : "Write JSON"}
    </button>
  )
  if (json || !typed)
    return (
      <div className="grid gap-2">
        <Textarea
          aria-label={label}
          className="max-h-48 min-h-20 bg-card font-mono text-xs"
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
        {other}
      </div>
    )
  return (
    <div className="grid gap-3">
      {fields.map((field) => (
        <Field
          key={field.name}
          label={
            field.optional && !partly ? `${field.name} (optional)` : field.name
          }
          note={
            field.note ||
            (field.kind === "list"
              ? "One on each line"
              : ["object", "json"].includes(field.kind)
                ? "As JSON"
                : "")
          }
        >
          {(id) => (
            <Control
              id={id}
              field={field}
              value={typed[field.name] ?? ""}
              onChange={(text) => set(field.name, text)}
            />
          )}
        </Field>
      ))}
      {other}
    </div>
  )
}

function Control(props: {
  id: string
  field: FormField
  value: string
  onChange: (text: string) => void
}) {
  const { id, field, value, onChange } = props
  const { kind, choices } = field
  const common = { id, required: !field.optional, value }
  if (kind === "choice" || kind === "yes or no") {
    const options =
      kind === "choice"
        ? choices.map((one, i) => [String(i), String(one)])
        : [
            ["yes", "Yes"],
            ["no", "No"],
          ]
    return (
      <NativeSelect
        {...common}
        className="w-full"
        onChange={(e) => onChange(e.target.value)}
      >
        <NativeSelectOption value="">
          {field.optional ? "Leave out" : "Choose…"}
        </NativeSelectOption>
        {options.map(([at, name]) => (
          <NativeSelectOption key={at} value={at}>
            {name}
          </NativeSelectOption>
        ))}
      </NativeSelect>
    )
  }
  if (kind === "number" || kind === "whole number")
    return (
      <Input
        {...common}
        type="number"
        step={kind === "number" ? "any" : 1}
        className="bg-card"
        onChange={(e) => onChange(e.target.value)}
      />
    )
  return (
    <Textarea
      {...common}
      rows={kind === "text" ? 1 : 2}
      className={cn(
        "max-h-40 min-h-9 bg-card",
        ["object", "json"].includes(kind) && "font-mono text-xs"
      )}
      onChange={(e) => onChange(e.target.value)}
    />
  )
}

/** An object as names and values, for reading. Anything else is shown by `children`. */
export function ObjectText(props: { text: string; children: React.ReactNode }) {
  const values = objectIn(props.text)
  if (!values) return props.children
  return (
    <dl className="grid grid-cols-[fit-content(10rem)_minmax(0,1fr)] gap-x-3 gap-y-1 text-sm">
      {Object.entries(values).map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="wrap-break-word opacity-75">{name}</dt>
          <dd className="wrap-anywhere whitespace-pre-wrap">{shown(value)}</dd>
        </div>
      ))}
    </dl>
  )
}

const KINDS = [
  ["text", "Text"],
  ["number", "Number"],
  ["whole number", "Whole number"],
  ["yes or no", "Yes or no"],
  ["choice", "One of these"],
  ["list", "List"],
  ["object", "Object"],
]

/** Which fields an agent takes or returns. */
export function FieldTable(props: {
  label: string
  empty: string
  rows: Row[]
  loose?: boolean // all of them may be left out
  disabled: boolean
  onChange: (rows: Row[]) => void
}) {
  const { label, rows, disabled, onChange } = props
  const set = (at: number, some: Partial<Row>) =>
    onChange(rows.map((r, i) => (i === at ? { ...r, ...some } : r)))
  return (
    <fieldset disabled={disabled} className="grid min-w-0 content-start gap-2">
      <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
        {label}
      </legend>
      {!rows.length && <p className="text-sm">{props.empty}</p>}
      {rows.map((row, i) => {
        const called = row.name || `field ${i + 1}`
        return (
          <div
            key={i}
            role="group"
            aria-label={called}
            className="grid gap-2 rounded-md border bg-card p-2"
          >
            <div className="flex gap-2">
              <Input
                required
                aria-label={`Name of ${called}`}
                placeholder="Name, such as amount"
                className="min-w-0 flex-1 font-mono text-xs"
                value={row.name}
                onChange={(e) => set(i, { name: e.target.value })}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`Remove ${called}`}
                title="Remove"
                onClick={() => onChange(rows.filter((_, at) => at !== i))}
              >
                <XIcon />
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <NativeSelect
                aria-label={`What ${called} holds`}
                className="w-36 shrink-0"
                value={row.kind}
                onChange={(e) =>
                  set(i, {
                    kind: e.target.value,
                    ...(e.target.value === "choice" ? { optional: false } : {}),
                  })
                }
              >
                {KINDS.map(([id, name]) => (
                  <NativeSelectOption key={id} value={id}>
                    {name}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
              {row.kind === "choice" ? (
                <Input
                  required
                  className="min-w-0 flex-1"
                  aria-label={`Choices of ${called}`}
                  placeholder="USD, EUR"
                  value={row.choices}
                  onChange={(e) => set(i, { choices: e.target.value })}
                />
              ) : props.loose ? null : (
                <Check
                  checked={row.optional}
                  onChange={(optional) => set(i, { optional })}
                >
                  May be left out
                </Check>
              )}
            </div>
          </div>
        )
      })}
      {!disabled && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="justify-self-start"
          onClick={() =>
            onChange([
              ...rows,
              { name: "", kind: "text", optional: false, choices: "" },
            ])
          }
        >
          <PlusIcon /> Add a field
        </Button>
      )}
    </fieldset>
  )
}
