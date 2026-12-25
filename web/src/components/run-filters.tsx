// Search and filters above the runs. What is chosen is in the address of the page.
import { ListFilterIcon, SearchIcon, XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Field } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
} from "@/components/ui/input-group"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { STATES } from "@/lib/format"
import { sourceOf, TIMES, type Filters, type Totals } from "@/lib/runs"
import { cn } from "@/lib/utils"

type Choice = { id: string; name: string }

export function RunFilters(props: {
  filters: Filters
  choices: Totals["choices"]
  onChange: (filters: Filters, quiet?: boolean) => void
}) {
  const { filters, choices, onChange } = props
  const [typed, setTyped] = useState<string | null>(null) // not in the address yet
  useEffect(() => {
    if (typed === null) return
    const timer = setTimeout(() => {
      onChange({ ...filters, q: typed }, true)
      setTyped(null)
    }, 250)
    return () => clearTimeout(timer)
  }, [typed, filters, onChange])
  const set = (name: keyof Filters, value: string) =>
    onChange({ ...filters, q: typed ?? filters.q, [name]: value })
  const more = [
    {
      name: "model" as const,
      label: "Model",
      choices: choices.model.map((id) => ({ id, name: id })),
    },
    {
      name: "version" as const,
      label: "Version",
      choices: choices.version.map((n) => ({
        id: String(n),
        name: `Version ${n}`,
      })),
    },
    {
      name: "from" as const,
      label: "From",
      choices: choices.from.map(({ id, name }) => ({
        id,
        name: sourceOf(id, name),
      })),
    },
  ].filter((one) => one.choices.length > 1 || filters[one.name])
  const on = more.filter((one) => filters[one.name])
  const nameOf = (one: (typeof more)[number]) =>
    one.choices.find((c) => c.id === filters[one.name])?.name ??
    filters[one.name]
  return (
    <div
      role="search"
      className="flex shrink-0 flex-wrap items-center gap-1.5 border-b px-3 py-2"
    >
      <InputGroup className="h-7 min-w-40 flex-1 bg-card dark:bg-card">
        <InputGroupAddon>
          <SearchIcon />
        </InputGroupAddon>
        <InputGroupInput
          aria-label="Search messages and replies"
          placeholder="Search messages and replies"
          maxLength={200}
          value={typed ?? filters.q ?? ""}
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Escape" || !e.currentTarget.value) return
            e.stopPropagation()
            setTyped("")
          }}
        />
      </InputGroup>
      <Select
        label="Result"
        any="Any result"
        value={filters.status}
        choices={choices.status.map((id) => ({ id, name: STATES[id] ?? id }))}
        onChange={(value) => set("status", value)}
      />
      <Select
        label="Time"
        any="All time"
        value={filters.time}
        choices={Object.entries(TIMES).map(([id, { name }]) => ({ id, name }))}
        onChange={(value) => set("time", value)}
      />
      {more.length > 0 && (
        <Popover>
          <PopoverTrigger
            render={
              <Button
                variant="ghost"
                size="icon-sm"
                title="More filters"
                aria-label={
                  on.length ? `More filters, ${on.length} on` : "More filters"
                }
                className={cn(on.length > 0 && "bg-accent text-primary")}
              />
            }
          >
            <ListFilterIcon />
          </PopoverTrigger>
          <PopoverContent align="end" className="w-60 gap-3">
            {more.map((one) => (
              <Field key={one.name} label={one.label}>
                {(at) => (
                  <Select
                    id={at}
                    wide
                    any="Any"
                    value={filters[one.name]}
                    choices={one.choices}
                    onChange={(value) => set(one.name, value)}
                  />
                )}
              </Field>
            ))}
          </PopoverContent>
        </Popover>
      )}
      {on.map((one) => (
        <Button
          key={one.name}
          variant="secondary"
          size="xs"
          className="max-w-48"
          title={`Remove the filter ${one.label}: ${nameOf(one)}`}
          onClick={() => set(one.name, "")}
        >
          <span className="truncate">{nameOf(one)}</span>
          <XIcon aria-label="Remove" />
        </Button>
      ))}
    </div>
  )
}

function Select(props: {
  id?: string
  label?: string
  any: string
  wide?: boolean
  value?: string
  choices: Choice[]
  onChange: (value: string) => void
}) {
  const { value = "", choices } = props
  // One from the address that no run has.
  const all =
    value && !choices.some((c) => c.id === value)
      ? [...choices, { id: value, name: STATES[value] ?? value }]
      : choices
  return (
    <NativeSelect
      id={props.id}
      size="sm"
      aria-label={props.label}
      className={cn(props.wide && "w-full", value && "font-medium")}
      value={value}
      onChange={(e) => props.onChange(e.target.value)}
    >
      <NativeSelectOption value="">{props.any}</NativeSelectOption>
      {all.map((c) => (
        <NativeSelectOption key={c.id} value={c.id}>
          {c.name}
        </NativeSelectOption>
      ))}
    </NativeSelect>
  )
}
