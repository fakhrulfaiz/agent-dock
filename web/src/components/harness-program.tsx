// The harness as a program of its own: a command to install it, and its name to type.
import { DownloadIcon, SquareTerminalIcon } from "lucide-react"
import { useState } from "react"

import { Line } from "@/components/copy-line"
import { Check, ConfirmInline, Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { get, messageOf, of, send } from "@/lib/api"
import type { Agent } from "@/lib/types"

/** An installed one that may ask here for a newer version. */
type Installed = { command: string; made: number; asked: number | null }

type Made = { path: string; name: string; size: number; minutes: number }

const COLORS = [
  { id: "", label: "Default", hex: "" },
  { id: "blue", label: "Blue", hex: "#3b82f6" },
  { id: "green", label: "Green", hex: "#22c55e" },
  { id: "amber", label: "Amber", hex: "#f59e0b" },
  { id: "purple", label: "Purple", hex: "#a855f7" },
  { id: "coral", label: "Coral", hex: "#f97316" },
  { id: "teal", label: "Teal", hex: "#14b8a6" },
] as const

export function HarnessProgram({ agent }: { agent: Agent }) {
  const [command, setCommand] = useState(agent.id)
  const [title, setTitle] = useState(agent.name)
  const [color, setColor] = useState("")
  const [greeting, setGreeting] = useState("")
  const [memory, setMemory] = useState(false)
  const [updates, setUpdates] = useState(true)
  const [runs, setRuns] = useState(false)
  const [installed, setInstalled] = useState<Installed[]>([])
  const [made, setMade] = useState<Made | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const [ending, setEnding] = useState("")
  const base = new URL(".", location.href.split("#")[0]).href.replace(/\/$/, "")
  const url = of(agent.id, "/program")
  const look = () =>
    get<{ clis: Installed[] }>(url).then(
      ({ clis }) => setInstalled(clis),
      (error) => setProblem(messageOf(error))
    )
  const end = async (one: string) => {
    try {
      const body = { command: one }
      setInstalled(
        (await send<{ clis: Installed[] }>("DELETE", url, body)).clis
      )
    } catch (error) {
      setProblem(messageOf(error))
    }
  }
  const make = async () => {
    setBusy(true)
    setProblem("")
    try {
      const look = {
        ...(title.trim() && title.trim() !== agent.name && { title: title.trim() }),
        ...(color && { color }),
        ...(greeting.trim() && { greeting: greeting.trim() }),
      }
      setMade(
        await send<Made>("POST", url, {
          command,
          memory,
          ...(Object.keys(look).length > 0 && { look }),
          ...(updates && { updates: base, runs }),
        })
      )
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  const address = made && new URL(made.path, location.href).href
  return (
    <Dialog
      onOpenChange={(open) => {
        setMade(null)
        setEnding("")
        if (open) {
          setProblem("")
          void look()
        }
      }}
    >
      <DialogTrigger
        render={
          <Button variant="outline">
            <SquareTerminalIcon />
            Get as CLI
          </Button>
        }
      />
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Get as CLI</DialogTitle>
        </DialogHeader>
        {made ? (
          <div className="grid min-w-0 gap-4">
            <Field label="Install" group>
              {() => (
                <Line text={`uv tool install --python 3.14 "${address}"`} />
              )}
            </Field>
            <Field label="Then, in the folder of a project" group>
              {() => <Line text={command} />}
            </Field>
            <details className="grid gap-3 rounded-lg border bg-well p-3">
              <summary className="cursor-pointer text-xs font-medium text-muted-foreground">
                More commands (update, uninstall, ACP)
              </summary>
              <div className="mt-3 grid gap-3">
                {updates && (
                  <Field label="Newest version, later" group>
                    {() => <Line text={`${command} update`} />}
                  </Field>
                )}
                <Field label="Uninstall" group>
                  {() => <Line text={`${command} uninstall`} />}
                </Field>
                <Field label="In an editor or another host, over ACP" group>
                  {() => <Line text={`${command} acp`} />}
                </Field>
              </div>
            </details>
            <details className="grid gap-3 rounded-lg border bg-well p-3">
              <summary className="cursor-pointer text-xs font-medium text-muted-foreground">
                Don&apos;t have uv yet?
              </summary>
              <div className="mt-3 grid gap-3">
                <Field label="Linux and macOS" group>
                  {() => (
                    <Line text="curl -LsSf https://astral.sh/uv/install.sh | sh" />
                  )}
                </Field>
                <Field label="Windows" group>
                  {() => (
                    <Line text='powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"' />
                  )}
                </Field>
              </div>
            </details>
            <div className="flex flex-wrap items-center gap-2">
              <p className="mr-auto text-xs text-muted-foreground">
                Anybody with this address can download it for {made.minutes}{" "}
                minutes
              </p>
              <Button
                type="button"
                variant="ghost"
                onClick={() => setMade(null)}
              >
                Back
              </Button>
              <Button
                variant="outline"
                nativeButton={false}
                render={
                  <a href={made.path} download={made.name}>
                    <DownloadIcon />
                    Download
                  </a>
                }
              />
            </div>
          </div>
        ) : (
          <div className="grid gap-4">
            <form
              className="grid gap-4"
              onSubmit={(e) => {
                e.preventDefault()
                void make()
              }}
            >
              <Field label="Command">
                {(id) => (
                  <Input
                    id={id}
                    className="font-mono"
                    value={command}
                    maxLength={40}
                    spellCheck={false}
                    autoCapitalize="none"
                    onChange={(e) => setCommand(e.target.value)}
                  />
                )}
              </Field>
              <Check checked={memory} onChange={setMemory}>
                With what it remembers
              </Check>
              <Check checked={updates} onChange={setUpdates}>
                <span className="grid">
                  Updates from this Agent dock
                  <span className="text-xs break-all text-muted-foreground">
                    {base}
                  </span>
                </span>
              </Check>
              {updates && (
                <Check checked={runs} onChange={setRuns}>
                  Send chats and cost to Runs
                </Check>
              )}
              <details className="rounded-lg border bg-well p-3">
                <summary className="cursor-pointer text-xs font-medium text-muted-foreground">
                  Appearance (name, colour, greeting)
                </summary>
                <div className="mt-3 grid gap-3">
                  <Field label="Name">
                    {(id) => (
                      <Input
                        id={id}
                        value={title}
                        maxLength={60}
                        placeholder={agent.name}
                        onChange={(e) => setTitle(e.target.value)}
                      />
                    )}
                  </Field>
                  <Field label="Colour" group>
                    {() => (
                      <div className="flex flex-wrap gap-1.5">
                        {COLORS.map((c) => (
                          <button
                            key={c.id || "default"}
                            type="button"
                            aria-pressed={color === c.id}
                            title={c.label}
                            onClick={() => setColor(c.id)}
                            className={`flex h-7 items-center gap-1.5 rounded-md border px-2 text-xs ${
                              color === c.id
                                ? "border-primary bg-accent font-medium"
                                : "border-transparent bg-card hover:bg-muted"
                            }`}
                          >
                            {c.hex && (
                              <span
                                className="size-2.5 rounded-full"
                                style={{ backgroundColor: c.hex }}
                              />
                            )}
                            {c.label}
                          </button>
                        ))}
                      </div>
                    )}
                  </Field>
                  <Field label="Opening words">
                    {(id) => (
                      <Input
                        id={id}
                        value={greeting}
                        maxLength={200}
                        placeholder="Optional greeting"
                        onChange={(e) => setGreeting(e.target.value)}
                      />
                    )}
                  </Field>
                </div>
              </details>
              <Problem>{problem}</Problem>
              <Button type="submit" className="justify-self-end" disabled={busy}>
                {busy ? "Making…" : "Make"}
              </Button>
            </form>
            {installed.length > 0 && (
              <div className="grid gap-2 border-t pt-3">
                <p className="text-xs font-medium text-muted-foreground">
                  Installed CLIs
                </p>
                <ul className="grid gap-1 text-sm">
                  {installed.map((one) => (
                    <li key={one.command} className="flex items-center gap-3">
                      <span className="font-mono">{one.command}</span>
                      <span className="flex-1 text-xs text-muted-foreground">
                        {one.asked
                          ? `Asked for updates ${new Date(one.asked * 1000).toLocaleDateString()}`
                          : "Has not asked for updates yet"}
                      </span>
                      {ending === one.command ? (
                        <ConfirmInline
                          verb="End"
                          onConfirm={() => {
                            setEnding("")
                            void end(one.command)
                          }}
                          onCancel={() => setEnding("")}
                        />
                      ) : (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => setEnding(one.command)}
                        >
                          End updates
                        </Button>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
