// What models cost. Usual models ship with their prices as of a date; a person's price counts first.
import { ChevronRightIcon, PencilIcon, PlusIcon, Trash2Icon } from "lucide-react"
import { useEffect, useState } from "react"

import { Card, Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { get, messageOf, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { cn } from "@/lib/utils"

type Price = {
  model: string
  input: number
  output: number
  cached: number | null
  from: "page" | "start"
}
type Shipped = Omit<Price, "from">
type Listed = {
  prices: Price[]
  unknown: string[]
  shipped?: Shipped[]
  as_of?: string
}

const NOTE = "US dollars for a million tokens"

export function Prices() {
  const [listed, setListed] = useState<Listed | null>(null)
  const [editing, setEditing] = useState<string | null>(null) // a model, or "" for a new one
  const [showShipped, setShowShipped] = useState(false)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    get<Listed>("/prices").then(setListed, (e) => setProblem(messageOf(e)))
  }, [])
  const change = async (method: "PUT" | "DELETE", body: object) => {
    setListed(await send<Listed>(method, "/prices", body))
    setEditing(null)
    await dock.refresh()
  }
  const remove = async (model: string) => {
    setProblem("")
    try {
      await change("DELETE", { model })
    } catch (error) {
      setProblem(messageOf(error))
    }
  }
  const missing = listed?.unknown ?? []
  return (
    <Card title="Prices" note={NOTE}>
      <Problem>{problem}</Problem>
      {listed && (listed.prices.length > 0 || missing.length > 0) && (
        <ul className="divide-y rounded-lg bg-well">
          {listed.prices.map((price) => (
            <li key={price.model} className="grid gap-2 px-3 py-2.5">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <div className="min-w-0 flex-1 basis-56">
                  <p className="font-mono text-xs leading-5 font-medium wrap-anywhere">
                    {price.model}
                  </p>
                  <p className="text-xs text-muted-foreground tabular-nums">
                    ${price.input} in, ${price.output} out
                    {price.cached !== null && `, $${price.cached} cached`}
                    {price.from === "start" &&
                      ". Set where agent-dock was started"}
                  </p>
                </div>
                {dock.canEdit && editing !== price.model && (
                  <div className="flex gap-2">
                    <Button
                      title="Change"
                      variant="outline"
                      size="icon-sm"
                      aria-label={`Change the price of ${price.model}`}
                      onClick={() => setEditing(price.model)}
                    >
                      <PencilIcon />
                    </Button>
                    {price.from === "page" && (
                      <Button
                        title="Remove"
                        variant="ghost"
                        size="icon-sm"
                        aria-label={`Remove the price of ${price.model}`}
                        onClick={() => void remove(price.model)}
                      >
                        <Trash2Icon />
                      </Button>
                    )}
                  </div>
                )}
              </div>
              {editing === price.model && (
                <PriceForm
                  price={price}
                  onSave={(body) => change("PUT", body)}
                  onClose={() => setEditing(null)}
                />
              )}
            </li>
          ))}
          {missing.map((model) => (
            <li key={model} className="grid gap-2 px-3 py-2.5">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <div className="min-w-0 flex-1 basis-56">
                  <p className="font-mono text-xs leading-5 font-medium wrap-anywhere">
                    {model}
                  </p>
                  <p className="text-xs text-warn">No price</p>
                </div>
                {dock.canEdit && editing !== model && (
                  <Button
                    size="sm"
                    aria-label={`Set the price of ${model}`}
                    onClick={() => setEditing(model)}
                  >
                    Set
                  </Button>
                )}
              </div>
              {editing === model && (
                <PriceForm
                  model={model}
                  onSave={(body) => change("PUT", body)}
                  onClose={() => setEditing(null)}
                />
              )}
            </li>
          ))}
        </ul>
      )}
      {listed && !listed.prices.length && !missing.length && !listed.shipped?.length && (
        <p className="text-sm text-muted-foreground">No prices yet</p>
      )}
      {listed && listed.shipped && listed.shipped.length > 0 && (
        <Collapsible open={showShipped} onOpenChange={setShowShipped}>
          <CollapsibleTrigger className="flex items-center gap-1.5 text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
            <ChevronRightIcon
              aria-hidden
              className={cn(
                "size-4 shrink-0 transition-transform",
                showShipped && "rotate-90"
              )}
            />
            Built-in prices{listed.as_of ? ` · ${listed.as_of}` : ""}
          </CollapsibleTrigger>
          <CollapsibleContent className="pt-2">
            <ul className="divide-y rounded-lg bg-well">
              {listed.shipped.map((price) => (
                <li key={price.model} className="grid gap-2 px-3 py-2.5">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                    <div className="min-w-0 flex-1 basis-56">
                      <p className="font-mono text-xs leading-5 font-medium wrap-anywhere">
                        {price.model}
                      </p>
                      <p className="text-xs text-muted-foreground tabular-nums">
                        ${price.input} in, ${price.output} out
                        {price.cached !== null && `, $${price.cached} cached`}
                      </p>
                    </div>
                    {dock.canEdit && editing !== price.model && (
                      <Button
                        title="Change"
                        variant="outline"
                        size="icon-sm"
                        aria-label={`Change the price of ${price.model}`}
                        onClick={() => setEditing(price.model)}
                      >
                        <PencilIcon />
                      </Button>
                    )}
                  </div>
                  {editing === price.model && (
                    <PriceForm
                      price={price}
                      onSave={(body) => change("PUT", body)}
                      onClose={() => setEditing(null)}
                    />
                  )}
                </li>
              ))}
            </ul>
          </CollapsibleContent>
        </Collapsible>
      )}
      {dock.canEdit &&
        listed &&
        (editing === "" ? (
          <PriceForm
            onSave={(body) => change("PUT", body)}
            onClose={() => setEditing(null)}
          />
        ) : (
          <Button
            variant="outline"
            size="sm"
            className="justify-self-start"
            onClick={() => setEditing("")}
          >
            <PlusIcon /> Add price
          </Button>
        ))}
    </Card>
  )
}

const KINDS = [
  { name: "input", label: "Input" },
  { name: "output", label: "Output" },
  { name: "cached", label: "Cached input" },
] as const

function PriceForm(props: {
  model?: string // known, so only its price is asked
  price?: Shipped
  onSave: (body: object) => Promise<void>
  onClose: () => void
}) {
  const { price } = props
  const known = price?.model ?? props.model
  const [model, setModel] = useState(known ?? "")
  const [values, setValues] = useState({
    input: String(price?.input ?? ""),
    output: String(price?.output ?? ""),
    cached: String(price?.cached ?? ""),
  })
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  return (
    <form
      autoComplete="off"
      className="grid gap-3 rounded-lg bg-well p-3"
      onSubmit={async (e) => {
        e.preventDefault()
        setBusy(true)
        setProblem("")
        try {
          await props.onSave({
            model: model.trim(),
            input: Number(values.input),
            output: Number(values.output),
            cached: values.cached.trim() ? Number(values.cached) : null,
          })
        } catch (error) {
          setProblem(messageOf(error))
          setBusy(false)
        }
      }}
    >
      {known === undefined && (
        <Field label="Model">
          {(id) => (
            <Input
              id={id}
              autoFocus
              required
              placeholder="As its provider names it"
              className="font-mono text-xs"
              value={model}
              onChange={(e) => setModel(e.target.value)}
            />
          )}
        </Field>
      )}
      <div className="grid gap-3 sm:grid-cols-3">
        {KINDS.map(({ name, label }) => (
          <Field key={name} label={label}>
            {(id) => (
              <Input
                id={id}
                type="number"
                min={0}
                step="any"
                autoFocus={known !== undefined && name === "input"}
                required={name !== "cached"}
                placeholder={name === "cached" ? "Same as input" : undefined}
                value={values[name]}
                onChange={(e) =>
                  setValues({ ...values, [name]: e.target.value })
                }
              />
            )}
          </Field>
        ))}
      </div>
      <Problem>{problem}</Problem>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={busy}>
          Save price
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={busy}
          onClick={props.onClose}
        >
          Cancel
        </Button>
      </div>
    </form>
  )
}
