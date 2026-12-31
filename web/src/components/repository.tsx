// Code at a Git address: a person sees what it is before it becomes an agent. Nothing of it is installed or run until then.
import { ChevronRightIcon, LoaderCircleIcon } from "lucide-react"
import { useState } from "react"

import { Listing } from "@/components/code"
import { Check, Field, Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { get, messageOf, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { idFrom, type Looked, type NewAgent } from "@/lib/new-agent"

const CHOOSE = "?" // no folder can be called that in an address

export function Repository(props: {
  form: NewAgent
  set: (change: Partial<NewAgent>) => void
}) {
  const { form, set } = props
  const { looked } = form
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  const look = async (body: object) => {
    setBusy(true)
    setProblem("")
    try {
      const found = await send<Looked>("POST", "/bring/look", body)
      const parts = `${found.address.replace(/\.git$/, "")}/${found.folder}`
      const last = parts.split("/").filter(Boolean).pop() ?? ""
      const called = last.replace(/\.ipynb$/i, "")
      set({
        looked: found,
        pages: found.pages[0] ?? null,
        ...(!form.name.trim() &&
          found.agent && { name: called, id: idFrom(called) }),
      })
    } catch (error) {
      setProblem(messageOf(error))
    }
    setBusy(false)
  }
  const start = () => {
    if (form.repository.trim() && !busy) void look({ address: form.repository })
  }
  return (
    <>
      <Field label="Address" note="#name for a branch, tag or commit">
        {(id) => (
          <div className="flex gap-2">
            <Input
              id={id}
              required
              autoCapitalize="none"
              spellCheck={false}
              placeholder="https://github.com/someone/agents"
              className="min-w-0 flex-1 font-mono text-xs"
              value={form.repository}
              onChange={(e) =>
                set({ repository: e.target.value, looked: null })
              }
              onKeyDown={(e) => {
                if (e.key !== "Enter") return
                e.preventDefault() // it would create the agent
                start()
              }}
            />
            <Button
              variant={looked ? "outline" : "default"}
              disabled={busy || !form.repository.trim() || !dock.canEdit}
              onClick={start}
            >
              {busy && (
                <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" />
              )}
              {busy ? "Looking…" : "Look at it"}
            </Button>
          </div>
        )}
      </Field>
      <Problem>{problem}</Problem>
      {looked && (
        <>
          {looked.folders.length > 0 &&
            typeof looked.folders[0] !== "string" && (
              <Field label="Choose a subfolder with the agent">
                {() => (
                  <div className="flex flex-wrap gap-2">
                    {looked.folders.map((folder) =>
                      typeof folder === "string" ? null : (
                        <Button
                          key={folder.path}
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busy}
                          onClick={() =>
                            void look({
                              looked: looked.looked,
                              folder: folder.path,
                            })
                          }
                        >
                          <span className="font-mono text-xs">
                            {folder.path}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            ({folder.hint})
                          </span>
                        </Button>
                      ),
                    )}
                  </div>
                )}
              </Field>
            )}
          {(looked.folders.length > 1 || !looked.agent) &&
            looked.folders.length > 0 &&
            typeof looked.folders[0] === "string" && (
              <Field label="Folder with the agent">
                {(id) => (
                  <NativeSelect
                    id={id}
                    className="w-full"
                    disabled={busy}
                    value={
                      looked.folders.includes(looked.folder) &&
                      (looked.agent || looked.folder)
                        ? looked.folder
                        : CHOOSE
                    }
                    onChange={(e) =>
                      void look({
                        looked: looked.looked,
                        folder: e.target.value,
                      })
                    }
                  >
                    <NativeSelectOption value={CHOOSE} disabled>
                      Choose
                    </NativeSelectOption>
                    {looked.folders.map((folder) =>
                      typeof folder !== "string" ? null : (
                        <NativeSelectOption key={folder} value={folder}>
                          {folder || "The whole repository"}
                        </NativeSelectOption>
                      ),
                    )}
                  </NativeSelect>
                )}
              </Field>
            )}
          {looked.problem && (
            <p role="status" className="text-sm text-warn">
              {looked.problem}
            </p>
          )}
          {looked.agent &&
            looked.pages.map((folder) => (
              <Check
                key={folder}
                checked={form.pages === folder}
                onChange={(yes) => set({ pages: yes ? folder : null })}
              >
                With the pages in {folder}
              </Check>
            ))}
          {looked.agent && <Found of={looked} agent={looked.agent} />}
        </>
      )}
    </>
  )
}

function Found(props: { of: Looked; agent: NonNullable<Looked["agent"]> }) {
  const { of, agent } = props
  const kind = dock.kinds[agent.framework]?.name ?? agent.framework
  return (
    <section
      aria-label="What is in it"
      className="grid gap-4 rounded-lg bg-well p-3"
    >
      <p className="text-sm">
        <span className="font-medium">{kind}</span>
        {agent.entry && (
          <>
            {" "}
            from <code className="font-mono text-xs">{agent.entry}</code>
          </>
        )}
        <span className="text-muted-foreground">
          , commit {of.commit.slice(0, 12)}
        </span>
      </p>
      <Facts title="Packages it installs" none="None">
        {agent.packages}
      </Facts>
      <Facts title="Keys it gets" none="None">
        {agent.env.map((e) => `${e.name}${e.set ? "" : " (not set yet)"}`)}
      </Facts>
      {agent.may_need.length > 0 && (
        <Facts title="Keys its example also names">{agent.may_need}</Facts>
      )}
      {agent.runs.length > 0 && (
        <Facts title="Commands it runs">{agent.runs}</Facts>
      )}
      <div>
        <h4 className="mb-1.5 text-xs font-medium text-muted-foreground">
          Files
        </h4>
        <ul className="max-h-96 divide-y overflow-y-auto rounded-lg bg-well">
          {of.files.map((file) => (
            <File
              key={`${of.looked}/${of.folder}/${file.path}`}
              looked={of.looked}
              path={file.path}
            />
          ))}
        </ul>
      </div>
    </section>
  )
}

const Facts = (props: {
  title: string
  note?: string
  none?: string
  children: string[]
}) => (
  <div>
    <h4 className="text-xs font-medium text-muted-foreground">{props.title}</h4>
    {props.note && (
      <p className="text-xs text-muted-foreground">{props.note}</p>
    )}
    {props.children.length ? (
      <ul className="font-mono text-xs leading-5 wrap-anywhere">
        {props.children.map((one) => (
          <li key={one}>{one}</li>
        ))}
      </ul>
    ) : (
      <p className="text-sm">{props.none}</p>
    )}
  </div>
)

function File({ looked, path }: { looked: string; path: string }) {
  const [text, setText] = useState<string | null>(null)
  const [problem, setProblem] = useState("")
  return (
    <li>
      <Collapsible
        onOpenChange={(open) => {
          if (open && text === null)
            get<{ text: string }>(
              `/bring/${looked}/file?path=${encodeURIComponent(path)}`
            ).then(
              (found) => setText(found.text),
              (error) => setProblem(messageOf(error))
            )
        }}
      >
        <CollapsibleTrigger className="group flex min-h-9 w-full items-center gap-2 px-3 text-left font-mono text-xs wrap-anywhere hover:bg-accent">
          <ChevronRightIcon
            aria-hidden
            className="size-3.5 shrink-0 text-muted-foreground transition-transform group-data-panel-open:rotate-90 motion-reduce:transition-none"
          />
          {path}
        </CollapsibleTrigger>
        <CollapsibleContent className="border-t">
          {text !== null && <Listing text={text} path={path} />}
          <Problem>{problem}</Problem>
        </CollapsibleContent>
      </Collapsible>
    </li>
  )
}
