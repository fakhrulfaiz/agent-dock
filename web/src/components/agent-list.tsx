import { ActivityIcon, LogOutIcon, PlusIcon, WorkflowIcon } from "lucide-react"
import { useState } from "react"

import { AgentTile } from "@/components/agent-tile"
import { StateIcon } from "@/components/state"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { dock } from "@/lib/dock"
import { STATES } from "@/lib/format"
import { linkTo } from "@/lib/route"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

export function AgentList(props: { open?: string; page: string }) {
  const { open, page } = props
  const { agents, runs, questions, canEdit } = useWatched(dock)
  const [words, setWords] = useState("")
  const [leaving, setLeaving] = useState(false)
  const wanted = words.trim().toLowerCase()
  const shown = agents.filter((a) =>
    `${a.name} ${a.id}`.toLowerCase().includes(wanted)
  )
  return (
    <nav
      aria-label="Agents"
      className="flex h-full min-h-0 flex-col gap-2 bg-sidebar p-1"
    >
      <div className="flex h-10 items-center gap-2 pl-2">
        <span
          aria-hidden
          className="grid size-6 place-items-center rounded-md bg-strong text-white"
        >
          <WorkflowIcon className="size-3.5" />
        </span>
        <h1 className="flex-1 text-[15px] font-semibold tracking-tight">
          Agent dock
        </h1>
        {canEdit && (
          <Button
            variant={page === "new" ? "default" : "outline"}
            size="sm"
            nativeButton={false}
            render={<a href="#/new" />}
          >
            <PlusIcon /> New
          </Button>
        )}
      </div>
      {(agents.length > 8 || words) && (
        <Input
          aria-label="Search agents"
          placeholder="Search"
          value={words}
          onChange={(e) => setWords(e.target.value)}
        />
      )}
      <ul className="min-h-0 flex-1 space-y-0.5 overflow-y-auto">
        {shown.map((a) => {
          const state = dock.stateOf(a)
          return (
            <li key={a.id}>
              <a
                href={linkTo(a.id)}
                aria-current={a.id === open ? "page" : undefined}
                className={cn(
                  "flex items-center gap-2.5 rounded-lg border border-transparent px-2 py-1.5 outline-none hover:bg-sidebar-accent/60 focus-visible:ring-2 focus-visible:ring-ring",
                  a.id === open &&
                    "border-border bg-sidebar-accent shadow-xs hover:bg-sidebar-accent"
                )}
              >
                <AgentTile id={a.id} name={a.name} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm leading-5 font-medium">
                    {a.name}
                  </span>
                  <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <span className="truncate">{dock.kindOf(a).name}</span>
                    {state !== "ready" && (
                      <span
                        className={cn(
                          "ml-auto flex shrink-0 items-center gap-1",
                          state === "failed" && "text-destructive",
                          ["needs_key", "input_required"].includes(state) &&
                            "text-warn",
                          state === "running" && "text-primary"
                        )}
                      >
                        <StateIcon state={state} />
                        {STATES[state]}
                      </span>
                    )}
                  </span>
                </span>
              </a>
            </li>
          )
        })}
        {!shown.length && (
          <li className="px-2 text-sm text-muted-foreground">
            {words ? "No match" : "No agents"}
          </li>
        )}
      </ul>
      <Button
        variant={page === "activity" ? "secondary" : "ghost"}
        size="sm"
        className="justify-start"
        nativeButton={false}
        render={<a href="#/activity" />}
      >
        <ActivityIcon /> Activity
        {runs.length > 0 && (
          <span className="ml-auto rounded-full bg-strong px-1.5 text-xs text-white tabular-nums">
            {runs.length}
            <span className="sr-only"> running</span>
          </span>
        )}
        {questions.length > 0 && (
          <span
            className={cn(
              "rounded-full bg-warn px-1.5 text-xs text-background tabular-nums",
              !runs.length && "ml-auto"
            )}
          >
            {questions.length}
            <span className="sr-only"> waiting for you</span>
          </span>
        )}
      </Button>
      {leaving ? (
        <div role="alert" className="from-below grid gap-2 p-2 text-sm">
          What you typed and did not save will be lost.
          <span className="flex gap-2">
            <Button
              variant="destructive"
              size="sm"
              onClick={() => dock.signOut()}
            >
              Sign out
            </Button>
            <Button
              variant="outline"
              size="sm"
              autoFocus
              onClick={() => setLeaving(false)}
            >
              Stay
            </Button>
          </span>
        </div>
      ) : (
        <Button
          variant="ghost"
          size="sm"
          className="justify-start"
          onClick={() => (dock.anyUnsaved ? setLeaving(true) : dock.signOut())}
        >
          <LogOutIcon /> Sign out
        </Button>
      )}
    </nav>
  )
}
