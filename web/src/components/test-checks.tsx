// What a test checks beside the words of the reply. Closed until a person wants more than words.
import { ChevronRightIcon } from "lucide-react"

import { Field } from "@/components/form"
import { ObjectForm } from "@/components/object-form"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import { moreOf, type Typed } from "@/lib/tests"
import type { Agent, Judge } from "@/lib/types"
import { useWatched } from "@/lib/watched"

const NAMES = "Steps or tools, with commas in between"

export function MoreChecks(props: {
  agent: Agent
  judge: Judge | null
  test: Typed
  onChange: (some: Partial<Typed>) => void
}) {
  const { agent, judge, test, onChange } = props
  useWatched(dock)
  const inside = dock.look(agent.id)?.inside
  const can = inside?.abilities
  // What this agent cannot tell is not offered. A test from the file that asks for it still shows it.
  const steps = !can || can.includes("steps")
  const counts = !can || can.includes("usage") || !!inside.connection
  const fields = inside?.returns.fields ?? []
  const some = moreOf(test)
  const text = (name: "uses" | "avoids", label: string, note?: string) => (
    <Field label={label} note={note}>
      {(id) => (
        <Input
          id={id}
          value={test[name]}
          onChange={(e) => onChange({ [name]: e.target.value })}
        />
      )}
    </Field>
  )
  const number = (
    name: "seconds" | "tokens" | "dollars" | "times" | "passes",
    label: string,
    more: React.ComponentProps<typeof Input>
  ) => (
    <Field label={label}>
      {(id) => (
        <Input
          id={id}
          type="number"
          value={test[name]}
          onChange={(e) => onChange({ [name]: e.target.value })}
          {...more}
        />
      )}
    </Field>
  )
  return (
    <Collapsible className="sm:col-span-2">
      <CollapsibleTrigger className="group flex min-h-7 items-center gap-1 rounded-sm text-xs font-medium text-muted-foreground hover:text-foreground">
        <ChevronRightIcon
          aria-hidden
          className="size-3.5 transition-transform group-data-panel-open:rotate-90 motion-reduce:transition-none"
        />
        More checks{some > 0 && ` (${some} set)`}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="grid gap-4 pt-2">
          {(steps || test.uses || test.avoids) && (
            <div className="grid gap-3 sm:grid-cols-2">
              {text("uses", "Must run", NAMES)}
              {text("avoids", "Must not run")}
            </div>
          )}
          {(fields.length > 0 || test.returns) && (
            <fieldset className="grid gap-2 rounded-lg bg-well p-3">
              <legend className="px-1 text-xs font-medium text-muted-foreground">
                Fields the reply must have
              </legend>
              <ObjectForm
                partly
                label="Fields as JSON"
                fields={fields}
                value={test.returns}
                onChange={(returns) => onChange({ returns })}
              />
            </fieldset>
          )}
          <div className="grid gap-3 sm:grid-cols-3">
            {number("seconds", "Seconds, at most", { min: 0, step: "any" })}
            {(counts || test.tokens) &&
              number("tokens", "Tokens, at most", { min: 1, step: 1 })}
            {(counts || test.dollars) &&
              number("dollars", "US dollars, at most", {
                min: 0,
                step: "any",
              })}
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            {number("times", "Times it is sent", {
              min: 1,
              max: 20,
              step: 1,
              placeholder: "1",
            })}
            {Number(test.times) > 1 &&
              number("passes", "Must pass", {
                min: 1,
                max: Number(test.times),
                step: 1,
                placeholder: "All",
              })}
          </div>
          {judge || test.judge ? (
            <Field
              label="What a good reply does"
              note={
                <>
                  {judge
                    ? `${judge.model} of ${judge.provider} reads the reply each time, which costs money.`
                    : "No model can judge it. Name one under judge in agent.yaml."}
                  {judge?.missing && (
                    <span className="text-warn">
                      {" "}
                      It needs {judge.missing}.
                    </span>
                  )}
                </>
              }
            >
              {(id) => (
                <Input
                  id={id}
                  placeholder="It names the total and asks for nothing else"
                  value={test.judge}
                  onChange={(e) => onChange({ judge: e.target.value })}
                />
              )}
            </Field>
          ) : (
            <a
              className="justify-self-start text-xs text-primary underline underline-offset-3"
              href={linkTo(agent.id, "code", "agent.yaml")}
            >
              Name a judge in agent.yaml to have a model check replies
            </a>
          )}
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}
