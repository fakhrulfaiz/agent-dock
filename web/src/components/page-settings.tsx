// What a web page gets beside the reply, and what it does for the agent: `shows` and `page_tools` in agent.yaml.
import { PlusIcon, XIcon } from "lucide-react"

import { Field } from "@/components/form"
import { FieldTable } from "@/components/object-form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { linkTo } from "@/lib/route"
import type { PageTool } from "@/lib/page-tools"

export function PageTools(props: {
  agent: string
  tools: PageTool[]
  disabled: boolean
  onChange: (tools: PageTool[]) => void
}) {
  const { tools, disabled, onChange } = props
  const set = (at: number, some: Partial<PageTool>) =>
    onChange(tools.map((t, i) => (i === at ? { ...t, ...some } : t)))
  return (
    <fieldset
      disabled={disabled}
      className="grid min-w-0 content-start gap-2 sm:col-span-2"
    >
      <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
        Tools that the page carries out
      </legend>
      {!tools.length && (
        <p className="text-sm">
          None. With one, the agent can ask your page to do something, such as
          to show a map.
        </p>
      )}
      {tools.map((tool, i) => {
        const called = tool.name || `tool ${i + 1}`
        return (
          <div
            key={i}
            role="group"
            aria-label={called}
            className="grid gap-3 rounded-md border bg-card p-3"
          >
            <div className="flex items-end gap-2">
              <Field label="Name" className="flex-1">
                {(id) => (
                  <Input
                    id={id}
                    required
                    pattern="[A-Za-z0-9_\-]{1,64}"
                    title="Letters, numbers, - and _"
                    placeholder="show_map"
                    className="font-mono text-xs"
                    value={tool.name}
                    onChange={(e) => set(i, { name: e.target.value })}
                  />
                )}
              </Field>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`Remove ${called}`}
                title="Remove"
                onClick={() => onChange(tools.toSpliced(i, 1))}
              >
                <XIcon />
              </Button>
            </div>
            <Field label="When the agent should use it">
              {(id) => (
                <Textarea
                  id={id}
                  required
                  rows={1}
                  className="max-h-40 min-h-9"
                  placeholder="Shows a place on the map of the page"
                  value={tool.about}
                  onChange={(e) => set(i, { about: e.target.value })}
                />
              )}
            </Field>
            {tool.schema ? (
              <p className="text-sm">
                What the page gets is a JSON Schema in{" "}
                <a
                  className="underline underline-offset-3"
                  href={linkTo(props.agent, "code", "agent.yaml")}
                >
                  agent.yaml
                </a>
                . Change it there.
              </p>
            ) : (
              <FieldTable
                label="What the page gets"
                empty="Nothing but the name."
                rows={tool.rows}
                disabled={disabled}
                onChange={(rows) => set(i, { rows })}
              />
            )}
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
              ...tools,
              { name: "", about: "", rows: [], schema: null },
            ])
          }
        >
          <PlusIcon /> Add a tool
        </Button>
      )}
    </fieldset>
  )
}
