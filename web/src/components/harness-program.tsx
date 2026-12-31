// The harness as a program of its own: a command to install it, and its name to type.
import { DownloadIcon, SquareTerminalIcon } from "lucide-react"
import { useState } from "react"

import { Line } from "@/components/copy-line"
import { Check, Field, Problem } from "@/components/form"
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

export function HarnessProgram({ agent }: { agent: Agent }) {
  const [command, setCommand] = useState(agent.id)
  const [memory, setMemory] = useState(false)
  const [updates, setUpdates] = useState(true)
  const [installed, setInstalled] = useState<Installed[]>([])
  const [made, setMade] = useState<Made | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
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
      setMade(
        await send<Made>("POST", url, {
          command,
          memory,
          ...(updates && { updates: base }),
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
        if (open) void look()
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
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Get as CLI</DialogTitle>
        </DialogHeader>
        {made ? (
          <div className="grid min-w-0 gap-4">
            <Field label="Install">
              {() => (
                <Line text={`uv tool install --python 3.14 "${address}"`} />
              )}
            </Field>
            <Field label="Then, in the folder of a project">
              {() => <Line text={command} />}
            </Field>
            {updates && (
              <Field label="Newest version, later">
                {() => <Line text={`${command} update`} />}
              </Field>
            )}
            <Field label="Uninstall">
              {() => <Line text={`${command} uninstall`} />}
            </Field>
            <Field label="In an editor or another host, over ACP">
              {() => <Line text={`${command} acp`} />}
            </Field>
            <Field label="Without uv, first: Linux and macOS">
              {() => (
                <Line text="curl -LsSf https://astral.sh/uv/install.sh | sh" />
              )}
            </Field>
            <Field label="Windows">
              {() => (
                <Line text='powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"' />
              )}
            </Field>
            <div className="flex flex-wrap items-center gap-3">
              <p className="mr-auto text-xs text-muted-foreground">
                Anybody with this address can download it for {made.minutes}{" "}
                minutes
              </p>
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
            <Problem>{problem}</Problem>
            <Button type="submit" className="justify-self-end" disabled={busy}>
              {busy ? "Making…" : "Make"}
            </Button>
            {installed.length > 0 && (
              <ul className="grid gap-1 border-t pt-3 text-sm">
                {installed.map((one) => (
                  <li key={one.command} className="flex items-center gap-3">
                    <span className="font-mono">{one.command}</span>
                    <span className="flex-1 text-xs text-muted-foreground">
                      {one.asked
                        ? `Asked for updates ${new Date(one.asked * 1000).toLocaleDateString()}`
                        : "Has not asked for updates yet"}
                    </span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => void end(one.command)}
                    >
                      End updates
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
