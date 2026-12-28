import {
  CheckIcon,
  ChevronRightIcon,
  DicesIcon,
  PlusIcon,
  Trash2Icon,
} from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Input, SecretInput } from "@/components/ui/input"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { cn } from "@/lib/utils"

type Variable = {
  name: string
  secret: boolean // its value never comes to the page
  maker: string | null // a key of a known provider, which all agents share
  from: "need" | "agent" | "page" | "start" | "file" | "code" | null
  later: string | null // what fills it in once that is started
  default: string // what the code takes when it is empty
  need: string | null // which of what it needs fills it in
  value: string | null
}
type Listed = { variables: Variable[]; suggested: string[] }

// Any long random text will do for these. Others with such names, like STRIPE_SECRET_KEY, come from a service.
const RANDOM =
  /^((DJANGO|FLASK|APP|JWT)_)?SECRET_KEY$|^(SESSION|JWT|AUTH|NEXTAUTH|COOKIE)_SECRET$/

const random = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(32)), (byte) =>
    byte.toString(16).padStart(2, "0")
  ).join("")

const FROM = {
  need: "Filled in",
  agent: "Saved for this agent",
  page: "Saved for all agents",
  start: "From the start of Agent dock",
  file: "From agent.yaml",
  code: "Optional",
}

/** The variables of env in agent.yaml, each with its value or a field for it. */
export function Variables(props: {
  id: string
  version: string
  open?: boolean // somebody came here for them
}) {
  const { id } = props
  const [listed, setListed] = useState<Listed | null>(null)
  const [problem, setProblem] = useState("")
  const [open, setOpen] = useState<boolean | null>(null) // until a person says, open when something is missing
  const load = useCallback(
    () =>
      get<Listed>(of(id, "/variables")).then(
        (found) => {
          setListed(found)
          setProblem("")
        },
        (error) => setProblem(messageOf(error))
      ),
    [id]
  )
  useEffect(() => {
    void load()
  }, [load, props.version])
  const there = !!listed
  useEffect(() => {
    if (there && props.open)
      document.getElementById("variables")?.scrollIntoView()
  }, [there, props.open])
  const act = async (todo: () => Promise<unknown>) => {
    setProblem("")
    try {
      await todo()
      await load()
      await dock.refresh()
      void dock.open(id, true)
    } catch (error) {
      setProblem(messageOf(error))
    }
  }
  const add = (name: string) =>
    act(async () => {
      const { version } = await get<{ version: string }>(
        filePath(id, "agent.yaml")
      )
      const { env } = await get<{ env: { name: string; key: string }[] }>(
        of(id, "/inside?about=1")
      )
      await send("PUT", of(id, "/settings"), {
        version,
        values: {
          env: [
            ...env.map((e) =>
              e.key === e.name ? e.name : `${e.name}=${e.key}`
            ),
            name,
          ],
        },
      })
    })
  if (!listed) return problem ? <Problem>{problem}</Problem> : null
  const { variables, suggested } = listed
  if (!variables.length && !suggested.length) return null
  const missing = variables.filter((v) => !v.from && !v.later).length
  const shown = open ?? (missing > 0 || !!props.open)
  return (
    <Collapsible
      id="variables"
      open={shown}
      onOpenChange={setOpen}
      className="overflow-hidden rounded-xl bg-well"
    >
      <h3>
        <CollapsibleTrigger className="flex w-full items-center gap-2 px-4 py-3 text-left text-sm font-semibold outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset">
          <ChevronRightIcon
            aria-hidden
            className={cn("size-4 transition-transform", shown && "rotate-90")}
          />
          <span className="min-w-0 flex-1">Environment variables</span>
          {missing > 0 && (
            <span className="rounded-full bg-warn-wash px-2 py-0.5 text-xs font-medium text-warn">
              {missing} missing
            </span>
          )}
        </CollapsibleTrigger>
      </h3>
      <CollapsibleContent className="grid gap-3 border-t p-4">
        <Problem>{problem}</Problem>
        {variables.map((v) => (
          <Row
            key={v.name}
            one={v}
            onSave={(value) =>
              act(() => send("PUT", of(id, `/variables/${v.name}`), { value }))
            }
            onRemove={() =>
              act(() => send("DELETE", of(id, `/variables/${v.name}`), {}))
            }
          />
        ))}
        {suggested.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">In the code</span>
            {suggested.map((name) => (
              <Button
                key={name}
                variant="outline"
                size="sm"
                className="max-w-full font-mono text-xs"
                title={`Add ${name} to agent.yaml`}
                aria-label={`Add ${name}`}
                disabled={!dock.canEdit}
                onClick={() => void add(name)}
              >
                <PlusIcon /> <span className="truncate">{name}</span>
              </Button>
            ))}
          </div>
        )}
      </CollapsibleContent>
    </Collapsible>
  )
}

function Row(props: {
  one: Variable
  onSave: (value: string) => Promise<void>
  onRemove: () => Promise<void>
}) {
  const { one } = props
  const [typed, setTyped] = useState<string | null>(null)
  const value = typed ?? one.value ?? ""
  const Field = one.secret ? SecretInput : Input
  return (
    <form
      autoComplete="off"
      className="grid items-center gap-x-3 gap-y-1 min-[700px]:grid-cols-[minmax(0,14rem)_minmax(0,1fr)]"
      onSubmit={async (e) => {
        e.preventDefault()
        await props.onSave(value)
        setTyped(null)
      }}
    >
      <label
        htmlFor={`var-${one.name}`}
        className="min-w-0 font-mono text-xs wrap-anywhere"
      >
        {one.name}
        <span
          className={cn(
            "block font-sans",
            one.from || one.later ? "text-muted-foreground" : "text-warn"
          )}
        >
          {one.need
            ? `From ${one.need}`
            : one.from
              ? FROM[one.from]
              : one.later
                ? `Filled in when you start ${one.later}`
                : "Missing"}
        </span>
      </label>
      <div className="flex min-w-0 items-center gap-2">
        <Field
          id={`var-${one.name}`}
          className="min-w-0 flex-1 font-mono text-xs"
          placeholder={
            one.from === "code"
              ? one.default
              : one.from && !one.value
                ? "Saved"
                : ""
          }
          disabled={!dock.canEdit || !!one.need}
          value={value}
          onChange={(e) => setTyped(e.target.value)}
        />
        {dock.canEdit && !one.need && (
          <Button
            type="submit"
            variant="outline"
            size="icon"
            title={`Save ${one.name}`}
            aria-label={`Save ${one.name}`}
            disabled={typed === null || !typed.trim()}
          >
            <CheckIcon />
          </Button>
        )}
        {dock.canEdit && !one.from && !one.later && RANDOM.test(one.name) && (
          <Button
            variant="outline"
            size="icon"
            title="Make a random one"
            aria-label={`Make a random ${one.name}`}
            onClick={() => void props.onSave(random())}
          >
            <DicesIcon />
          </Button>
        )}
        {dock.canEdit && one.from === "agent" && (
          <Button
            variant="ghost"
            size="icon"
            title={`Remove ${one.name}`}
            aria-label={`Remove ${one.name}`}
            onClick={() => {
              setTyped(null)
              void props.onRemove()
            }}
          >
            <Trash2Icon />
          </Button>
        )}
      </div>
    </form>
  )
}
