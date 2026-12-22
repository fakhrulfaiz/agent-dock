import { ActivityIcon, LogOutIcon, PlusIcon } from "lucide-react"
import { useState } from "react"

import { State } from "@/components/state"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

export function AgentList(props: { open?: string; page: string }) {
  const { open, page } = props
  const { agents, runs, canEdit } = useWatched(dock)
  const [words, setWords] = useState("")
  const wanted = words.trim().toLowerCase()
  const shown = agents.filter((a) =>
    `${a.name} ${a.id}`.toLowerCase().includes(wanted)
  )
  return (
    <nav
      aria-label="Agents"
      className="flex h-full min-h-0 flex-col gap-2 bg-sidebar p-2"
    >
      <div className="flex items-center justify-between pl-2">
        <h1 className="text-sm font-semibold">Agent dock</h1>
        {canEdit && (
          <Button
            variant={page === "new" ? "secondary" : "ghost"}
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
                  "block rounded-md px-2 py-1.5 outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring",
                  a.id === open && "bg-sidebar-accent"
                )}
              >
                <span className="block truncate text-sm font-medium">
                  {a.name}
                </span>
                {state === "ready" ? (
                  <span className="text-xs text-muted-foreground">
                    {dock.kindOf(a).name}
                  </span>
                ) : (
                  <State state={state} />
                )}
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
          <span className="ml-auto rounded-full bg-primary px-1.5 text-xs text-primary-foreground tabular-nums">
            {runs.length}
          </span>
        )}
      </Button>
      <Button
        variant="ghost"
        size="sm"
        className="justify-start"
        onClick={() => dock.signOut()}
      >
        <LogOutIcon /> Sign out
      </Button>
    </nav>
  )
}
