// An agent with code from elsewhere: nothing of it is installed or run before a person presses Set up.
import { DownloadIcon, LoaderCircleIcon, WrenchIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import { dock } from "@/lib/dock"
import { linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { useWatched } from "@/lib/watched"

export function SetUp({ agent }: { agent: Agent }) {
  useWatched(dock)
  const { id } = agent
  const look = dock.look(id)
  const { problem = "", where } = look?.inside ?? {}
  const place = where && `${where.file}:${Math.round(where.line)}`
  if (look?.busy)
    return (
      <Middle>
        <LoaderCircleIcon
          aria-hidden
          className="size-6 animate-spin text-primary motion-reduce:animate-none"
        />
        <p role="status">Installing its packages and loading it…</p>
      </Middle>
    )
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
      {dock.canEdit && (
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
          <Button onClick={() => void dock.open(id, true)}>
            <DownloadIcon /> {problem ? "Try again" : "Set up"}
          </Button>
        </div>
      )}
    </Middle>
  )
}

const Middle = ({ children }: { children: React.ReactNode }) => (
  <div className="mx-auto flex h-full max-w-md flex-col items-center justify-center gap-4 p-6 text-center text-sm">
    {children}
  </div>
)
