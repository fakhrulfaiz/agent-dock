// An agent with code from elsewhere: nothing of it is installed or run before a person presses Set up.
import {
  DownloadIcon,
  LoaderCircleIcon,
  SquareIcon,
  WrenchIcon,
} from "lucide-react"
import { useEffect, useState } from "react"

import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import type { Edited, FileChange } from "@/lib/edits"
import { money } from "@/lib/format"
import { linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { useWatched } from "@/lib/watched"

const dollars = (amount: number) => money({ amount, currency: "USD" })

type Found = { changes: FileChange[]; clash: string | null; check?: unknown }

export function SetUp({ agent }: { agent: Agent }) {
  useWatched(dock)
  const { id } = agent
  const [doing, setDoing] = useState(false) // a press is on its way
  const [wrong, setWrong] = useState("")
  const look = dock.look(id)
  const job = dock.setUpOf(id)
  // One may be under way from before this page was loaded.
  useEffect(() => void dock.followSetUp(id), [id])

  const act = async (work: () => Promise<unknown>) => {
    setDoing(true)
    setWrong("")
    try {
      await work()
    } catch (error) {
      setWrong(messageOf(error))
    }
    setDoing(false)
  }
  const save = async () => {
    const found = await get<Found>(of(id, "/ask/changes"))
    // A change of the check of each answer has to be seen first.
    if (found.check) return dock.seeChanges(id, true)
    const unsaved = found.changes.find((c) => {
      const draft = dock.drafts.get(`${id} ${c.path}`)
      return draft && draft.text !== draft.saved
    })
    if (unsaved)
      throw new Error(
        `${unsaved.path} has text in Code that is not saved. Save it there first`
      )
    if (found.changes.length) {
      const shown = Object.fromEntries(
        found.changes.map((c) => [c.path, [c.version, c.becomes]])
      )
      const done = await send<Edited>("POST", of(id, "/ask/save"), { shown })
      dock.dropFiles(
        id,
        done.changes.map((c) => c.path)
      )
      await dock.refresh()
    }
    await dock.setUp(id, false)
  }

  if (job?.doing === "repairing")
    return (
      <Middle>
        <Spinner />
        <p role="status">
          Repairing it, try {job.round} of {job.most}…
        </p>
        <p className="text-xs wrap-anywhere text-muted-foreground">
          {job.problem}
        </p>
        <p className="text-xs text-muted-foreground">
          {job.by}
          {job.cost !== null && ` · ${dollars(job.cost)}`}
        </p>
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            disabled={doing}
            onClick={() => void act(() => dock.stopSetUp(id))}
          >
            <SquareIcon /> Stop
          </Button>
          <button
            type="button"
            className="underline underline-offset-3"
            onClick={() => dock.watchSetUp(id)}
          >
            Watch
          </button>
        </div>
        <Problem>{wrong}</Problem>
      </Middle>
    )
  if (job?.doing === "loading" || look?.busy)
    return (
      <Middle>
        <Spinner />
        <p role="status">Installing its packages and loading it…</p>
      </Middle>
    )
  if (job?.end === "repaired")
    return (
      <Middle>
        <p role="status">It works now</p>
        <p className="text-xs text-muted-foreground">
          {job.files.length === 1 ? "1 file" : `${job.files.length} files`}{" "}
          changed{job.cost !== null && ` · ${dollars(job.cost)}`}
        </p>
        {dock.canEdit && (
          <div className="flex flex-wrap justify-center gap-2">
            <Button variant="outline" onClick={() => dock.seeChanges(id, true)}>
              See changes
            </Button>
            <Button disabled={doing} onClick={() => void act(save)}>
              Save
            </Button>
          </div>
        )}
        <Problem>{wrong}</Problem>
      </Middle>
    )

  const ended =
    job?.end === "failed" || job?.end === "stopped" ? job : undefined
  const problem = ended?.problem || look?.inside?.problem || ""
  const where = ended?.problem ? ended.where : look?.inside?.where
  const place = where && `${where.file}:${Math.round(where.line)}`
  const why = ended?.why || (ended?.end === "stopped" ? "Stopped" : "")
  return (
    <Middle>
      {problem ? (
        <p role="alert" className="wrap-anywhere text-destructive">
          {problem}{" "}
          {place && (
            <a
              className="underline underline-offset-3"
              href={linkTo(id, "code", place)}
            >
              {place}
            </a>
          )}
        </p>
      ) : (
        <p>Set up installs its packages and runs its code.</p>
      )}
      {why && (
        <p className="text-xs wrap-anywhere text-muted-foreground">
          {why}
          {ended!.cost !== null && ` · ${dollars(ended!.cost)}`}
        </p>
      )}
      {dock.canEdit && (
        <>
          <div className="flex flex-wrap justify-center gap-2">
            {problem && (
              <Button
                variant="outline"
                onClick={() =>
                  dock.ask(
                    id,
                    `This agent does not load: ${problem}${place ? ` (${place})` : ""}. Repair it, or write a small file that wraps the code.`
                  )
                }
              >
                <WrenchIcon /> Repair
              </Button>
            )}
            <Button
              disabled={doing}
              onClick={() => void act(() => dock.setUp(id))}
            >
              <DownloadIcon /> {problem || ended ? "Try again" : "Set up"}
            </Button>
          </div>
          <label
            className="flex items-center gap-1.5 text-xs text-muted-foreground"
            title="The most that repairing may cost. With a subscription the cost is not known, so only the tries limit it"
          >
            Stops at $
            <Input
              type="number"
              min={0}
              max={100}
              step={0.05}
              aria-label="Limit for repairing, in US dollars"
              className="h-7 w-20"
              value={dock.repairLimit}
              onChange={(e) => (dock.repairLimit = e.target.value)}
            />
          </label>
        </>
      )}
      <Problem>{wrong}</Problem>
    </Middle>
  )
}

const Spinner = () => (
  <LoaderCircleIcon
    aria-hidden
    className="size-6 animate-spin text-primary motion-reduce:animate-none"
  />
)

const Middle = ({ children }: { children: React.ReactNode }) => (
  <div className="mx-auto flex h-full max-w-md flex-col items-center justify-center gap-4 p-6 text-center text-sm">
    {children}
  </div>
)
