// Code with several agents: which of them answers. One that leads the others is found by the service.
import { XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import type { Agent } from "@/lib/types"

type Part = { entry: string; framework: string; uses: string[] }
type Parts = { now: string | null; alone: boolean; agents: Part[] }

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
        {found.agents.map((one) => (
          <NativeSelectOption key={one.entry} value={one.entry}>
            {short(one.entry)}
            {one.uses.length > 0 && `, leads ${one.uses.length}`}
          </NativeSelectOption>
        ))}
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
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-2 text-sm">
      <span>{found.agents.length} agents in this code. Runs</span>
      <Choice agent={agent} found={found} />
      <Button
        variant="ghost"
        size="icon-sm"
        className="ml-auto"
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
