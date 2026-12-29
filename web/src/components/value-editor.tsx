// A value of the state of a graph, to be changed: text as text, messages one by one, and anything else as JSON.
import { PlusIcon, Trash2Icon } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"

type Message = { type: string; content: string; [more: string]: unknown }

const WHO: Record<string, string> = {
  human: "Person",
  ai: "Agent",
  system: "Instructions",
  tool: "Tool",
}

const areMessages = (value: unknown): value is Message[] =>
  Array.isArray(value) &&
  value.length > 0 &&
  value.every(
    (one) =>
      one && typeof one === "object" && one.type in WHO && "content" in one
  ) &&
  value.every((one) => typeof one.content === "string")

const isEmpty = (value: unknown): value is Message[] =>
  Array.isArray(value) && value.length === 0

/** Whether a part of it was too long to be kept, so that saving it would lose something. */
export function isCut(value: unknown): boolean {
  if (typeof value === "string")
    return (
      /\n… and \d+ more characters$/.test(value) ||
      /^… \d+ before these were not kept$/.test(value)
    )
  return (
    value !== null &&
    typeof value === "object" &&
    Object.values(value).some(isCut)
  )
}

export function ValueEditor(props: {
  label: string
  value: unknown
  type?: string // as the code says, when it has no value yet
  placeholder?: string
  /** The new value, or nothing while what is typed is no value. */
  onChange: (value: { is: unknown } | null) => void
}) {
  const { label, value, onChange } = props
  if (areMessages(value) || (props.type === "messages" && isEmpty(value)))
    return (
      <ul className="grid gap-2">
        {value.map((one, i) => (
          <li key={`${value.length} ${i}`} className="grid gap-1">
            <div className="flex items-center text-xs text-muted-foreground">
              <span className="flex-1">{WHO[one.type]}</span>
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Remove message ${i + 1}`}
                title="Remove"
                onClick={() => onChange({ is: value.toSpliced(i, 1) })}
              >
                <Trash2Icon />
              </Button>
            </div>
            <Textarea
              aria-label={`${label}, message ${i + 1}`}
              className="max-h-60 min-h-9 text-sm"
              placeholder={props.placeholder}
              value={one.content}
              onChange={(e) =>
                onChange({
                  is: value.with(i, { ...one, content: e.target.value }),
                })
              }
            />
          </li>
        ))}
        <li>
          <Button
            variant="ghost"
            size="xs"
            onClick={() =>
              onChange({
                is: [
                  ...value,
                  {
                    type: value.at(-1)?.type === "human" ? "ai" : "human",
                    content: "",
                  },
                ],
              })
            }
          >
            <PlusIcon /> Message
          </Button>
        </li>
      </ul>
    )
  if (typeof value === "boolean" || props.type === "bool")
    return (
      <NativeSelect
        aria-label={label}
        value={typeof value === "boolean" ? String(value) : ""}
        onChange={(e) =>
          onChange(e.target.value ? { is: e.target.value === "true" } : null)
        }
      >
        {typeof value !== "boolean" && <NativeSelectOption value="" />}
        <NativeSelectOption value="true">Yes</NativeSelectOption>
        <NativeSelectOption value="false">No</NativeSelectOption>
      </NativeSelect>
    )
  if (typeof value === "string")
    return (
      <Textarea
        aria-label={label}
        placeholder={props.placeholder}
        className="max-h-80 min-h-9 text-sm"
        value={value}
        onChange={(e) => onChange({ is: e.target.value })}
      />
    )
  return <JsonEditor {...props} />
}

function JsonEditor(props: {
  label: string
  value: unknown
  placeholder?: string
  onChange: (value: { is: unknown } | null) => void
}) {
  const [text, setText] = useState(
    props.value === undefined ? "" : JSON.stringify(props.value, null, 2)
  )
  const [wrong, setWrong] = useState(false)
  return (
    <Textarea
      aria-label={props.label}
      aria-invalid={wrong}
      placeholder={props.placeholder}
      spellCheck={false}
      className="max-h-80 min-h-9 font-mono text-xs"
      value={text}
      onChange={(e) => {
        setText(e.target.value)
        try {
          props.onChange({ is: JSON.parse(e.target.value) })
          setWrong(false)
        } catch {
          // What had no value yet may become text.
          const free = props.value === null || props.value === undefined
          setWrong(!free)
          props.onChange(free ? { is: e.target.value } : null)
        }
      }}
    />
  )
}
