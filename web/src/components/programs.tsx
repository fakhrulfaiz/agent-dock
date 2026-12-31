// The coding agents on this computer: whether each is there, and which accounts a person signed in to.
import { ChevronRightIcon, LoaderCircleIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Accounts } from "@/components/account"
import { BrandIcon } from "@/components/brand-icon"
import { Line } from "@/components/copy-line"
import { Card, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { get, messageOf, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import type { Program } from "@/lib/types"
import { cn } from "@/lib/utils"

export function Install(props: {
  program: Program
  onInstalled: (programs: Program[]) => void
}) {
  const { id, name, can_install, install } = props.program
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  if (install && !can_install) {
    return (
      <div className="grid gap-2 rounded-lg bg-well p-3">
        <p className="text-sm font-medium">{name} is not installed yet</p>
        <Line text={install} />
      </div>
    )
  }
  return (
    <div className="grid gap-3 rounded-lg bg-well p-3">
      <div>
        <p className="text-sm font-medium">
          {name} is not installed for agent-dock yet
        </p>
        <p className="text-xs text-muted-foreground">
          {can_install
            ? "agent-dock gets it from npm and keeps it in its own folder. It can take 500 MB, and nothing else on the computer changes."
            : "Needs Node.js. Install it from nodejs.org, then start agent-dock again."}
        </p>
      </div>
      {can_install && (
        <Button
          className="justify-self-start"
          disabled={busy}
          onClick={async () => {
            setBusy(true)
            setProblem("")
            try {
              const found = await send<{ programs: Program[] }>(
                "POST",
                `/programs/${id}/install`,
                {}
              )
              props.onInstalled(found.programs)
            } catch (error) {
              setProblem(messageOf(error))
              setBusy(false)
            }
          }}
        >
          {busy && (
            <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" />
          )}
          {busy ? `Installing ${name}…` : `Install ${name}`}
        </Button>
      )}
      <p role="status" className="text-xs text-muted-foreground empty:hidden">
        {busy && "This can take a few minutes."}
      </p>
      <Problem>{problem}</Problem>
    </div>
  )
}

/** In a few words, and whether it is good news. */
function stateOf(p: Program): [string, boolean] {
  if (p.missing.length) return ["Not installed", false]
  if (!p.sign_in_as) return ["Installed", true]
  const names = [...(p.signed_in ? ["your usual account"] : []), ...p.accounts]
  return names.length
    ? [`Signed in: ${names.join(", ")}`, true]
    : ["Not signed in", false]
}

export function Programs() {
  const [programs, setPrograms] = useState<Program[] | null>(null)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    get<{ programs: Program[] }>("/programs").then(
      (found) => setPrograms(found.programs),
      (error) => setProblem(messageOf(error))
    )
  }, [])
  return (
    <Card title="Coding agents">
      <Problem>{problem}</Problem>
      {programs && (
        <ul className="divide-y rounded-lg bg-well">
          {programs.map((p) => (
            <Row key={p.id} program={p} onChange={setPrograms} />
          ))}
        </ul>
      )}
    </Card>
  )
}

function Row(props: {
  program: Program
  onChange: (programs: Program[]) => void
}) {
  const { program } = props
  const [account, setAccount] = useState("")
  const [says, good] = stateOf(program)
  return (
    <li>
      <Collapsible disabled={!dock.canEdit}>
        <CollapsibleTrigger className="group/row flex min-h-12 w-full items-center gap-3 rounded-lg px-3 py-2 text-left outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring disabled:hover:bg-transparent">
          <BrandIcon name={program.id} className="size-5 shrink-0" />
          <span className="min-w-0 flex-1">
            <span className="block text-sm font-medium">{program.name}</span>
            <span
              className={cn(
                "block text-xs wrap-anywhere",
                good ? "text-ok" : "text-muted-foreground"
              )}
            >
              {says}
            </span>
          </span>
          {dock.canEdit && (
            <ChevronRightIcon
              aria-hidden
              className="size-4 shrink-0 text-muted-foreground transition-transform duration-200 ease-out-expo group-aria-expanded/row:rotate-90 motion-reduce:transition-none"
            />
          )}
        </CollapsibleTrigger>
        <CollapsibleContent className="px-3 pt-1 pb-3">
          {program.missing.length ? (
            <Install program={program} onInstalled={props.onChange} />
          ) : program.sign_in_as ? (
            <Accounts
              program={program}
              value={account}
              onChange={setAccount}
              onChecked={props.onChange}
            />
          ) : (
            <div className="grid gap-2 text-sm text-muted-foreground">
              {program.name} signs in inside a terminal. Run this there once:
              <Line text={program.sign_in} />
            </div>
          )}
        </CollapsibleContent>
      </Collapsible>
    </li>
  )
}
