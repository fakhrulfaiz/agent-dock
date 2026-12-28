import {
  EyeIcon,
  EyeOffIcon,
  KeyRoundIcon,
  SquareTerminalIcon,
  UsersIcon,
  WorkflowIcon,
} from "lucide-react"
import { useState } from "react"

import { StateIcon } from "@/components/state"
import { Button } from "@/components/ui/button"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupInput,
} from "@/components/ui/input-group"
import { dock } from "@/lib/dock"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const AGENTS = [WorkflowIcon, UsersIcon, SquareTerminalIcon]

/** The first node of the board: the agents come after it. */
export function SignIn() {
  const { refused } = useWatched(dock)
  const [value, setValue] = useState("")
  const [shown, setShown] = useState(false)
  const [busy, setBusy] = useState(false)
  const wrong = Boolean(refused) && !busy
  return (
    <main className="grid min-h-svh place-items-center bg-[radial-gradient(var(--dots)_1px,transparent_1px)] bg-size-[20px_20px] bg-center p-4">
      <div className="flex w-full max-w-88 flex-col items-center">
        <div
          aria-hidden
          className="flex flex-col items-center [@media(max-height:560px)]:hidden"
        >
          <span className="rounded-full bg-muted px-4 py-1 text-xs text-muted-foreground">
            Start
          </span>
          <svg width="12" height="40" className="fill-none stroke-edge">
            <path d="M6,0V38M2,33L6,39L10,33" strokeWidth="1.5" />
          </svg>
        </div>
        <form
          className={cn(
            "grid w-full gap-4 rounded-xl border border-transparent bg-card p-6 shadow-panel transition-[border-color,box-shadow] duration-200",
            busy && "border-primary ring-3 ring-primary/25",
            wrong && "border-destructive ring-3 ring-destructive/15"
          )}
          onSubmit={async (e) => {
            e.preventDefault()
            if (!value.trim() || busy) return
            setBusy(true)
            await dock.signIn(value.trim())
            setBusy(false)
          }}
        >
          <div className="flex items-center gap-3">
            <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-accent text-primary">
              <KeyRoundIcon aria-hidden className="size-4.5" />
            </span>
            <div className="min-w-0 flex-1">
              <h1 className="text-lg leading-tight font-semibold">
                Agent dock
              </h1>
              <p className="text-sm text-muted-foreground">
                Sign in to see your agents
              </p>
            </div>
            {(busy || wrong) && (
              <StateIcon state={busy ? "running" : "failed"} pops />
            )}
          </div>
          <div className="grid gap-1.5">
            <label htmlFor="token" className="text-sm font-medium">
              Token
            </label>
            <InputGroup className="h-10">
              <InputGroupInput
                id="token"
                type={shown ? "text" : "password"}
                className="font-mono"
                autoComplete="off"
                spellCheck={false}
                autoFocus
                aria-invalid={wrong}
                aria-describedby="token-help"
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
              <InputGroupAddon align="inline-end">
                <InputGroupButton
                  size="icon-xs"
                  aria-label={shown ? "Hide the token" : "Show the token"}
                  onClick={() => setShown(!shown)}
                >
                  {shown ? <EyeOffIcon /> : <EyeIcon />}
                </InputGroupButton>
              </InputGroupAddon>
            </InputGroup>
            {wrong && (
              <p role="alert" className="from-below text-sm text-destructive">
                {refused}
              </p>
            )}
            <p id="token-help" className="text-xs text-muted-foreground">
              The value of <code className="font-mono">DOCK_TOKEN</code>{" "}
              agent-dock was started with.
            </p>
          </div>
          <Button type="submit" className="h-10" aria-disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </Button>
        </form>
        <div
          aria-hidden
          className="flex w-60 flex-col [@media(max-height:560px)]:hidden"
        >
          <svg
            viewBox="0 0 240 48"
            className={cn("fill-none", busy ? "stroke-primary" : "stroke-edge")}
            strokeWidth="1.5"
          >
            <path
              className={cn(busy && "flows")}
              strokeDasharray="7 4"
              d="M120,0V46M120,0V14Q120,20 114,20H26Q20,20 20,26V46M120,14Q120,20 126,20H214Q220,20 220,26V46"
            />
            <path d="M16,41L20,47L24,41M116,41L120,47L124,41M216,41L220,47L224,41" />
          </svg>
          <div className="flex justify-between">
            {AGENTS.map((Icon, i) => (
              <span
                key={i}
                className="grid size-10 place-items-center rounded-lg bg-card text-muted-foreground shadow-soft"
              >
                <Icon className="size-4.5" />
              </span>
            ))}
          </div>
        </div>
      </div>
    </main>
  )
}
