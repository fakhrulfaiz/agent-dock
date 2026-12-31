// A coding agent changes a copy of the open agent. A person looks at what it did, and saves it or not.
import {
  ArrowLeftIcon,
  ArrowUpIcon,
  AtSignIcon,
  PaperclipIcon,
  PlusIcon,
  RotateCcwIcon,
  SquareIcon,
  SquareSlashIcon,
  Undo2Icon,
  XIcon,
} from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"

import { useAttaching } from "@/components/attaching"
import { Attached } from "@/components/attachments"
import { Answer, Sent } from "@/components/chat-view"
import { EarlierChats } from "@/components/earlier-chats"
import { EffortPicker } from "@/components/effort-picker"
import { Check, Problem } from "@/components/form"
import { ImproveCard } from "@/components/improve-card"
import { ModelPicker } from "@/components/model-picker"
import { Diff } from "@/components/steps"
import { Queue } from "@/components/queue"
import { TryChange } from "@/components/try-change"
import { useTypingMenu, type Mention } from "@/components/typing-menu"
import { Bubble, BubbleContent } from "@/components/ui/bubble"
import { Button } from "@/components/ui/button"
import { Message, MessageContent } from "@/components/ui/message"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { Textarea } from "@/components/ui/textarea"
import { ApiError, get, messageOf, of, send } from "@/lib/api"
import { changeOf } from "@/lib/diff"
import { dock } from "@/lib/dock"
import { takeBack, type Edited, type FileChange } from "@/lib/edits"
import type { Agent, Command, Graph, Model, Where } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

type Choices = {
  choices: { id: string; name: string; program: string; needs: string | null }[]
  choice: string | null
  models: Model[] // of the chosen coding agent; empty when it does not tell them
  model: string | null // chosen here; null is its usual one
  usual: string | null
  own_setup: boolean
  asks_me: boolean // it asks before each command; else it decides itself
  run: string | null // the run that the last repair was about
  offered: boolean // whether what follows is known: the program tells it once it was started
  commands: Command[]
  efforts: Model[]
  effort: string | null
  plans: boolean
}
/** The nodes of a graph and of those inside it. */
const nodesOf = (graph?: Graph | null): Mention[] =>
  (graph?.nodes ?? []).flatMap((n) => [
    ...(n.file
      ? [
          {
            name: n.title ?? n.id,
            about: "node",
            words: `${n.title ?? n.id} (${n.file}${n.line ? `:${n.line}` : ""})`,
          },
        ]
      : []),
    ...nodesOf(n.graph),
  ])
/** It opens files itself, so it takes every kind. */
const EVERY = { any: true, text: true, types: [] }
type Found = {
  changes: FileChange[]
  clash: string | null
  check?: { before: unknown; after: unknown } | null // the check of each answer
}
type Checked = {
  ok: boolean
  problem?: string
  where?: Where | null
  warnings?: string[] | null
}

const LONG = 400 // characters of a request, such as one that the dock wrote

/** A request. A long one shows its beginning, and the rest on a press. */
function Said({ text }: { text: string }) {
  const [open, setOpen] = useState(false)
  const long = text.length > LONG
  return (
    <>
      <Bubble>
        <BubbleContent className="whitespace-pre-wrap">
          <span className={cn(long && !open && "line-clamp-4")}>{text}</span>
        </BubbleContent>
      </Bubble>
      {long && (
        <button
          type="button"
          aria-expanded={open}
          className="cursor-pointer self-end rounded-sm px-3 text-xs text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          onClick={() => setOpen(!open)}
        >
          {open ? "Show less" : "Show all"}
        </button>
      )}
    </>
  )
}

export function AskPanel({ agent }: { agent: Agent }) {
  useWatched(dock)
  const { id } = agent
  const chat = useWatched(dock.helper(id))
  const about = dock.asking.get(id)
  const improve = useWatched(dock.improve(id))
  const rounds = improve.rounds.length + (improve.running ? 0.5 : 0)
  const [who, setWho] = useState<Choices | null>(null)
  const [found, setFound] = useState<Found>({ changes: [], clash: null })
  const [opened, setOpened] = useState(false)
  const looking = opened || dock.seeing.has(id)
  const setLooking = (open: boolean) => {
    setOpened(open)
    if (!open) dock.seeChanges(id, false)
  }
  const [checked, setChecked] = useState<Checked | null>(null)
  const [saved, setSaved] = useState<Edited | null>(null)
  const [doing, setDoing] = useState("") // what is under way, in one word
  const [problem, setProblem] = useState("")
  const box = useRef<HTMLTextAreaElement>(null)
  const end = useRef<HTMLDivElement>(null)
  const [paths, setPaths] = useState<string[] | null>(null)
  const [blind, setBlind] = useState(false) // it could not tell what it offers

  const act = async (words: string, work: () => Promise<void>) => {
    setDoing(words)
    setProblem("")
    try {
      await work()
    } catch (error) {
      setProblem(messageOf(error))
    }
    setDoing("")
  }
  const compare = useCallback(
    () =>
      get<Found>(of(id, "/ask/changes")).then((now) => {
        setFound(now)
        setChecked(null)
      }),
    [id]
  )

  useEffect(() => {
    get<Choices>(of(id, "/ask")).then(setWho, (e) => setProblem(messageOf(e)))
  }, [id, about])
  // What it changed is known when it is done, or waits for an answer.
  useEffect(() => {
    if (!chat.busy) compare().catch((e) => setProblem(messageOf(e)))
  }, [chat.busy, compare, agent.version, rounds])
  useEffect(() => {
    const at = box.current
    at?.focus({ preventScroll: true })
    at?.setSelectionRange(at.value.length, at.value.length)
  }, [])
  const size = `${chat.turns.length} ${chat.last?.answer.length} ${chat.last?.steps.length} ${chat.last?.state}`
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" }) // some browsers return a promise
  }, [size])

  const program = who?.choices.find((c) => c.id === who.choice)
  // The program is started for this, as the first message would. No model is asked.
  const unknown = Boolean(program && !program.needs && !who!.offered)
  const kind = `${who?.choice} ${who?.own_setup} ${who?.asks_me}`
  useEffect(() => {
    if (!unknown || blind || chat.busy) return
    let gone = false
    send<Choices>("POST", of(id, "/ask/look"), {}).then(
      (now) => {
        if (gone) return
        setBlind(!now.offered)
        setWho(now)
      },
      () => !gone && setBlind(true) // the first message will say why
    )
    return () => {
      gone = true
    }
  }, [id, unknown, blind, kind, chat.busy])
  // An answer to a question goes to the program, which waits for a text.
  const takes = !!program && chat.last?.state !== "input_required"
  const adding = useAttaching({
    chat,
    to: { name: program?.name ?? "", files: EVERY },
    takes,
    box,
  })
  const empty = !chat.draft.trim() && !(takes && chat.files.length)
  const choose = (what: Record<string, unknown>) =>
    void act("choose", async () => {
      setWho(await send<Choices>("POST", of(id, "/ask"), what))
      setBlind(false)
    })
  const inside = dock.look(id)?.inside
  const typing = useTypingMenu({
    box,
    draft: chat.draft,
    write: (text) => chat.write(text),
    commands: unknown && !blind ? null : (who?.commands ?? []),
    mentions: paths && [
      ...nodesOf(inside?.graph),
      ...paths.map((path) => ({ name: path, about: "", words: `@${path}` })),
    ],
    onMention: () => {
      get<{ files: { path: string }[] }>(of(id, "/files")).then(
        ({ files }) => setPaths(files.map((f) => f.path)),
        () => setPaths([])
      )
    },
    more: who && !who.own_setup && !chat.busy && (
      <button
        type="button"
        className="w-full cursor-pointer border-t px-3 py-2 text-left text-xs text-primary outline-none hover:bg-muted focus-visible:bg-muted"
        onClick={() => {
          choose({ own_setup: true })
          box.current?.focus()
        }}
      >
        Add my own skills, plugins and tools
      </button>
    ),
  })
  const waits = chat.busy || (Boolean(chat.held()) && takes)
  const { changes, clash } = found
  const many = changes.length === 1 ? "1 file" : `${changes.length} files`
  const unsaved = changes
    .map((c) => c.path)
    .find((path) => {
      const draft = dock.drafts.get(`${id} ${path}`)
      return draft && draft.text !== draft.saved
    })
  const mode =
    chat.plan && who?.plans ? "plan" : who?.asks_me ? "asks" : "decides"
  const setMode = (now: string) => {
    chat.planFirst(now === "plan")
    if (now !== "plan" && (now === "asks") !== who?.asks_me)
      choose({ asks_me: now === "asks" })
  }
  const nextMode = () => {
    const modes = ["decides", "asks", ...(who?.plans ? ["plan"] : [])]
    setMode(modes[(modes.indexOf(mode) + 1) % modes.length])
  }
  const tell = (words: string) => {
    chat.write(words)
    setLooking(false)
    requestAnimationFrame(() => {
      const at = box.current
      at?.focus()
      at?.setSelectionRange(at.value.length, at.value.length)
    })
  }
  const request = () => {
    setSaved(null)
    setProblem("")
    adding.forget()
    void chat.send()
  }
  const startOver = () =>
    act("start", async () => {
      await send("DELETE", of(id, "/ask"), {})
      chat.restart()
      setLooking(false)
      setSaved(null)
      await compare()
    })
  const save = () =>
    act("save", async () => {
      const shown = Object.fromEntries(
        changes.map((c) => [c.path, [c.version, c.becomes]])
      )
      const done = await send<Edited>("POST", of(id, "/ask/save"), {
        shown,
      }).catch(async (error) => {
        // Something else is there by now. Show that, so that the next try can work.
        if (error instanceof ApiError && error.status === 409) await compare()
        throw error
      })
      dock.dropFiles(
        id,
        done.changes.map((c) => c.path)
      )
      setSaved(done)
      setLooking(false)
      await dock.refresh()
      await compare()
    })

  return (
    <aside
      aria-label="Ask a coding agent"
      className="from-right flex h-full min-h-0 flex-col bg-card"
      onKeyDown={(e) => {
        if (e.key !== "Escape") return
        e.stopPropagation()
        if (looking) setLooking(false)
        else if (chat.busy) {
          if (chat.task && !chat.stopping) void chat.cancel()
        } else dock.stopAsking(id)
      }}
    >
      <header className="flex items-center gap-2 border-b p-3">
        <h3 className="min-w-0 flex-1 text-sm font-semibold">
          {looking ? `Changes in ${many}` : "Ask a coding agent"}
        </h3>
        {!looking && (
          <>
            <Button
              aria-label="New conversation"
              variant="ghost"
              size="icon-sm"
              title="New conversation. The changes stay"
              disabled={
                chat.busy || improve.running || Boolean(doing) || !chat.last
              }
              onClick={() => {
                chat.restart()
                box.current?.focus()
              }}
            >
              <PlusIcon />
            </Button>
            <EarlierChats
              agent={id}
              chat={chat}
              disabled={chat.busy || improve.running || Boolean(doing)}
            />
          </>
        )}
        {(chat.turns.length > 0 || changes.length > 0) && !looking && (
          <Button
            aria-label="Start over"
            variant="ghost"
            size="icon-sm"
            title="Forgets this conversation and its changes that are not saved"
            disabled={chat.busy || improve.running || Boolean(doing)}
            onClick={() => void startOver()}
          >
            <RotateCcwIcon />
          </Button>
        )}
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Close"
          onClick={() => dock.stopAsking(id)}
        >
          <XIcon />
        </Button>
      </header>
      {looking ? (
        <>
          <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] content-start gap-3 overflow-y-auto p-3">
            <p className="text-sm text-muted-foreground">
              Not saved yet. Checking runs this code on your computer.
            </p>
            {changes.map((c) => (
              <div key={c.path} className="grid gap-1">
                {c.after === null && (
                  <p className="text-xs text-warn">This file is removed</p>
                )}
                <Diff
                  change={changeOf(
                    c.path,
                    c.before,
                    c.after ?? "",
                    c.version === null
                  )}
                />
              </div>
            ))}
            {clash && (
              <p className="text-sm text-warn">
                {clash} was changed in the agent meanwhile. Start over, so the
                coding agent sees it.
              </p>
            )}
            {found.check && (
              <p className="text-sm text-warn">
                {!found.check.after
                  ? "It removes the check of each answer."
                  : found.check.before
                    ? "This changes the check of each answer."
                    : "It adds a check of each answer."}
              </p>
            )}
            {unsaved && (
              <p className="text-sm text-warn">
                {unsaved} has text in Code that is not saved. Save it there
                first.
              </p>
            )}
            {changes.length > 0 && !clash && (
              <TryChange agent={agent} run={who?.run ?? null} onTell={tell} />
            )}
          </div>
          <footer className="grid gap-2 border-t p-3">
            {checked &&
              (checked.ok ? (
                <div role="status" className="grid gap-1 text-sm">
                  <p className="text-ok">It loads</p>
                  {checked.warnings?.map((words) => (
                    <p key={words} className="text-warn">
                      {words}
                    </p>
                  ))}
                </div>
              ) : (
                <div className="grid gap-1.5">
                  <p role="alert" className="text-sm text-destructive">
                    It does not load: {checked.problem}
                  </p>
                  <Button
                    variant="outline"
                    size="sm"
                    className="justify-self-start"
                    onClick={() => {
                      const { problem: why, where } = checked
                      const at = where ? ` (${where.file}:${where.line})` : ""
                      tell(`It does not load now: ${why}${at}. Repair it.`)
                    }}
                  >
                    Ask to repair it
                  </Button>
                </div>
              ))}
            <Problem>{problem}</Problem>
            <div className="flex flex-wrap gap-2">
              <Button
                disabled={Boolean(doing || clash || unsaved) || !changes.length}
                onClick={() => void save()}
              >
                {doing === "save" ? "Saving…" : "Save"}
              </Button>
              <Button
                variant="outline"
                disabled={Boolean(doing)}
                onClick={() =>
                  void act("check", async () =>
                    setChecked(
                      await send<Checked>("POST", of(id, "/ask/check"), {})
                    )
                  )
                }
              >
                {doing === "check" ? "Loading…" : "Check that it loads"}
              </Button>
              <Button variant="ghost" onClick={() => setLooking(false)}>
                <ArrowLeftIcon /> Back
              </Button>
            </div>
          </footer>
        </>
      ) : (
        <>
          <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] content-start gap-4 overflow-y-auto p-3">
            {who && !who.choices.length ? (
              <p className="text-sm text-muted-foreground">
                There is no coding agent on this computer. Install OpenCode,
                Codex, Claude Agent or Antigravity CLI, or{" "}
                <a
                  className="text-primary underline underline-offset-3"
                  href="#/connect"
                >
                  connect your own
                </a>
                .
              </p>
            ) : (
              <p className="text-sm text-muted-foreground">
                It works on a copy of {agent.name}. You see the changes and save
                them, or not. It uses your own account
                {program && ` with ${program.program}`}, which can cost money.
              </p>
            )}
            {chat.turns.map((turn) => (
              <div key={turn.id} className="grid gap-4">
                <Message align="end">
                  <MessageContent>
                    <Sent chat={chat} turn={turn} />
                    {turn.said && <Said text={turn.said} />}
                  </MessageContent>
                </Message>
                <Answer
                  turn={turn}
                  queued=""
                  agent={agent}
                  chat={chat}
                  onAnswer={(i) => void chat.answer(i)}
                />
              </div>
            ))}
            <div ref={end} />
          </div>
          <footer className="grid gap-2 border-t p-3">
            {saved && (
              <div className="flex items-center gap-2 text-sm">
                <span role="status" className="flex-1">
                  Saved. New messages use it.
                </span>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={Boolean(doing)}
                  onClick={() =>
                    void act("undo", async () => {
                      await takeBack(id, saved)
                      setSaved(null)
                      await dock.refresh()
                    })
                  }
                >
                  <Undo2Icon /> Undo
                </Button>
              </div>
            )}
            {program && (
              <ImproveCard
                agent={agent}
                helper={program.name}
                busy={chat.busy || Boolean(doing || clash)}
              />
            )}
            {changes.length > 0 && !chat.busy && !improve.running && (
              <div className="flex items-center gap-2 rounded-md bg-accent px-2.5 py-1.5 text-sm">
                <span role="status" className="flex-1">
                  {many} changed
                </span>
                <Button size="sm" onClick={() => setLooking(true)}>
                  Look at the changes
                </Button>
              </div>
            )}
            <Problem>{problem || chat.problem || adding.wrong}</Problem>
            {program?.needs && (
              <p className="text-sm text-warn">
                {program.name} needs {program.needs}
              </p>
            )}
            <Queue chat={chat} box={box} />
            {typing.menu}
            <form
              className={cn(
                "grid gap-2 rounded-lg",
                adding.over && "ring-3 ring-ring/50"
              )}
              {...adding.target}
              onSubmit={(e) => {
                e.preventDefault()
                request()
              }}
            >
              {adding.picker}
              {takes && (
                <div className="-mx-3 -mt-3">
                  <Attached files={chat.files} onRemove={adding.remove} />
                </div>
              )}
              <Textarea
                ref={box}
                rows={3}
                className="max-h-[40svh]"
                aria-label="What to change"
                placeholder="What should change?"
                value={chat.draft}
                onChange={(e) => {
                  chat.write(e.target.value)
                  typing.onSelect()
                }}
                onSelect={typing.onSelect}
                onKeyDown={(e) => {
                  if (typing.onKeyDown(e)) return
                  if (e.key === "Tab" && e.shiftKey && program) {
                    e.preventDefault()
                    if (!chat.busy && !doing) nextMode()
                    return
                  }
                  if (e.key === "ArrowUp" && !chat.draft && chat.last?.said) {
                    e.preventDefault()
                    chat.write(chat.last.said)
                    return
                  }
                  if (
                    e.key !== "Enter" ||
                    e.shiftKey ||
                    e.nativeEvent.isComposing
                  )
                    return
                  e.preventDefault()
                  if (!empty && program) request()
                }}
              />
              {program && (
                <Check
                  checked={who!.own_setup}
                  disabled={chat.busy || Boolean(doing)}
                  onChange={(own_setup) => choose({ own_setup })}
                >
                  <span title="Off: it starts faster and reads far fewer tokens">
                    With my own skills, plugins and tools
                  </span>
                </Check>
              )}
              {program && (
                <div className="flex min-w-0 items-center gap-1">
                  {takes && (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      aria-label="Add files"
                      title="Add files"
                      onClick={adding.choose}
                    >
                      <PaperclipIcon />
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label="Commands and skills"
                    title="Commands and skills (/)"
                    onClick={() => typing.begin("/")}
                  >
                    <SquareSlashIcon />
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    aria-label="Mention a file or a node"
                    title="Mention a file or a node (@)"
                    onClick={() => typing.begin("@")}
                  >
                    <AtSignIcon />
                  </Button>
                  <span className="flex-1" />
                  {who!.models.length > 1 && (
                    <ModelPicker
                      models={who!.models}
                      value={who!.model ?? who!.usual ?? ""}
                      disabled={chat.busy || Boolean(doing)}
                      onChange={(model) => choose({ model })}
                    />
                  )}
                  <EffortPicker
                    chat={chat}
                    efforts={who!.efforts}
                    usual={who!.effort}
                    disabled={chat.busy}
                  />
                </div>
              )}
              <div className="flex items-center gap-2">
                {program && (
                  <NativeSelect
                    aria-label="Mode"
                    title={`${
                      {
                        asks: "Asks you before each command and web page",
                        decides:
                          "Reads, searches and checks its work by itself. Asks you only for what matters",
                        plan: "Changes nothing before you accept its plan",
                      }[mode]
                    } (Shift+Tab)`}
                    className="w-36 shrink-0"
                    value={mode}
                    disabled={chat.busy || Boolean(doing)}
                    onChange={(e) => setMode(e.target.value)}
                  >
                    <NativeSelectOption value="decides">
                      Decides itself
                    </NativeSelectOption>
                    <NativeSelectOption value="asks">
                      Asks me
                    </NativeSelectOption>
                    {who!.plans && (
                      <NativeSelectOption value="plan">
                        Plans first
                      </NativeSelectOption>
                    )}
                  </NativeSelect>
                )}
                {who && who.choices.length > 0 && (
                  <NativeSelect
                    aria-label="Coding agent"
                    className="min-w-0 flex-1"
                    value={who.choice ?? ""}
                    disabled={chat.busy || Boolean(doing)}
                    onChange={(e) => choose({ choice: e.target.value })}
                  >
                    {who.choices.map((c) => (
                      <NativeSelectOption key={c.id} value={c.id}>
                        {c.name}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                )}
                {chat.busy && (
                  <Button
                    type="button"
                    variant="destructive"
                    className="ml-auto"
                    size={empty ? "default" : "icon"}
                    aria-label="Stop"
                    title="Stop (Esc)"
                    disabled={!chat.task || chat.stopping}
                    onClick={() => void chat.cancel()}
                  >
                    <SquareIcon /> {empty && "Stop"}
                  </Button>
                )}
                {(!chat.busy || !empty) && (
                  <Button
                    type="submit"
                    className={cn(!chat.busy && "ml-auto")}
                    title={waits ? "Goes when it is done" : undefined}
                    disabled={empty || !program || chat.loading}
                  >
                    <ArrowUpIcon /> {waits ? "Queue" : "Ask"}
                  </Button>
                )}
              </div>
            </form>
          </footer>
        </>
      )}
    </aside>
  )
}
