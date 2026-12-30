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
import { messageOf, of, send } from "@/lib/api"
import type { Agent } from "@/lib/types"

type Made = { path: string; name: string; size: number; minutes: number }

export function HarnessProgram({ agent }: { agent: Agent }) {
  const [command, setCommand] = useState(agent.id)
  const [memory, setMemory] = useState(false)
  const [made, setMade] = useState<Made | null>(null)
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  const make = async () => {
    setBusy(true)
    setProblem("")
    try {
      setMade(
        await send<Made>("POST", of(agent.id, "/program"), { command, memory })
      )
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  const address = made && new URL(made.path, location.href).href
  return (
    <Dialog onOpenChange={() => setMade(null)}>
      <DialogTrigger
        render={
          <Button variant="outline">
            <SquareTerminalIcon />
            Get as program
          </Button>
        }
      />
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Get as program</DialogTitle>
        </DialogHeader>
        {made ? (
          <div className="grid min-w-0 gap-4">
            <Field label="Install">
              {() => <Line text={`uv tool install "${address}"`} />}
            </Field>
            <Field label="Then, in the folder of a project">
              {() => <Line text={command} />}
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
            <Problem>{problem}</Problem>
            <Button type="submit" className="justify-self-end" disabled={busy}>
              {busy ? "Making…" : "Make"}
            </Button>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}
