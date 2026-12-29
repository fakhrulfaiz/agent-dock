// Code with several agents: which of them answers. One that leads the others is found by the service.
import { XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  NativeSelect,
  NativeSelectOptGroup,
  NativeSelectOption,
} from "@/components/ui/native-select"
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import type { Agent } from "@/lib/types"

type Part = {
  entry: string
  framework: string
  uses: string[]
  runs_in?: string[]
  web?: boolean
}
type Parts = { now: string | null; alone: boolean; agents: Part[] }

/** Those that have others work for them. Projects often keep an older one beside it. */
const mains = (found: Parts) =>
  found.agents.filter((one) => one.uses.length || one.web)

const short = (entry: string) => entry.split(":").reverse().join(" in ")

function useParts(agent: Agent) {
  const [found, setFound] = useState<Parts | null>(null)
  useEffect(() => {
    let gone = false
    get<Parts>(of(agent.id, "/parts")).then(
      (parts) => gone || setFound(parts),
      () => {} // then there is nothing to choose
    )
    return () => void (gone = true)
  }, [agent.id, agent.version])
  return found
}

/** The list to choose from. Empty when the code has only one. */
export function PartChoice({ agent }: { agent: Agent }) {
  const found = useParts(agent)
  return found && <Choice agent={agent} found={found} />
}

function Choice({ agent, found }: { agent: Agent; found: Parts }) {
  const [busy, setBusy] = useState(false)
  const [wrong, setWrong] = useState("")
  if (found.agents.length < 2) return null
  const choose = async (entry: string) => {
    setBusy(true)
    setWrong("")
    try {
      await send("PUT", of(agent.id, "/parts"), { entry })
      dock.dropFiles(agent.id, ["agent.yaml"])
      await dock.refresh()
      await dock.open(agent.id, true)
    } catch (error) {
      setWrong(messageOf(error))
    }
    setBusy(false)
  }
  const leads = mains(found)
  const option = (one: Part) => (
    <NativeSelectOption key={one.entry} value={one.entry}>
      {[
        short(one.entry),
        one.uses.length > 0 && `uses ${one.uses.length} others`,
        one.runs_in?.length &&
          `${one.web ? "web app" : "in"} ${one.runs_in[0]}`,
      ]
        .filter(Boolean)
        .join(", ")}
    </NativeSelectOption>
  )
  return (
    <>
      <NativeSelect
        size="sm"
        aria-label="The agent that answers"
        value={found.now ?? ""}
        disabled={busy || !dock.canEdit}
        onChange={(e) => void choose(e.target.value)}
      >
        {!found.now && (
          <NativeSelectOption value="" disabled>
            Another one
          </NativeSelectOption>
        )}
        {leads.length > 0 ? (
          <>
            <NativeSelectOptGroup label="Main agents">
              {leads.map(option)}
            </NativeSelectOptGroup>
            <NativeSelectOptGroup label="Single agents">
              {found.agents.filter((one) => !leads.includes(one)).map(option)}
            </NativeSelectOptGroup>
          </>
        ) : (
          found.agents.map(option)
        )}
      </NativeSelect>
      <Problem>{wrong}</Problem>
    </>
  )
}

/** Above the graph, while the code has agents that the chosen one does not use. */
export function OtherParts({ agent }: { agent: Agent }) {
  const found = useParts(agent)
  const name = `agent-dock.parts.${agent.id}`
  const [closed, setClosed] = useState(() => !!localStorage.getItem(name))
  if (!found?.alone || found.agents.length < 2 || closed) return null
  const leads = mains(found).length
  return (
    <div className="flex items-start gap-2 border-b px-4 py-2 text-sm">
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-2">
        <span>
          {leads > 1
            ? `${leads} main agents in this code. The one that answers:`
            : `${found.agents.length} agents in this code. The one that answers:`}
        </span>
        <Choice agent={agent} found={found} />
      </div>
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label="Close"
        title="Close. It stays under Settings"
        onClick={() => {
          localStorage.setItem(name, "1")
          setClosed(true)
        }}
      >
        <XIcon />
      </Button>
    </div>
  )
}
