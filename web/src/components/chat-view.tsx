import {
  ArrowUpIcon,
  PaperclipIcon,
  PlusIcon,
  SquareIcon,
  XIcon,
} from "lucide-react"
import { useRef, useState } from "react"

import { Attached, Files } from "@/components/attachments"
import { Reply } from "@/components/markdown"
import { ModelPicker } from "@/components/model-picker"
import { ObjectForm, ObjectText } from "@/components/object-form"
import { Block, Changes, Plan, Steps } from "@/components/steps"
import { Bubble, BubbleContent } from "@/components/ui/bubble"
import { Button } from "@/components/ui/button"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from "@/components/ui/input-group"
import { Marker, MarkerContent } from "@/components/ui/marker"
import { Message, MessageContent } from "@/components/ui/message"
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@/components/ui/message-scroller"
import {
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceLine,
  TraceTitle,
} from "@/components/ui/trace"
import { takesFiles, wrongWith } from "@/lib/attachments"
import { lineOf } from "@/lib/objects"
import type { Chat, Turn } from "@/lib/chat"
import { dock } from "@/lib/dock"
import { duration, money, tokens, useNow } from "@/lib/format"
import { linkTo } from "@/lib/route"
import type { Agent, Ask, Model } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

/** The models to choose from: those of agent.yaml, else those the agent's program has. */
function offerOf(agent: Agent) {
  const inside = dock.look(agent.id)?.inside
  const program = agent.models.length ? [] : (inside?.models ?? [])
  const names = new Map(program.map((m) => [m.id, m.name]))
  const ids = new Set(
    [agent.model, ...agent.models, ...names.keys()].filter((id) => id !== null)
  )
  const models: Model[] = [...ids]
    .filter(Boolean)
    .map((id) => ({ id, name: names.get(id) ?? id }))
  const usual =
    agent.model ??
    (agent.models.length ? null : inside?.model) ??
    models[0]?.id ??
    ""
  return { models, usual }
}

export function ChatView(props: { agent: Agent; onHide?: () => void }) {
  const { agent } = props
  useWatched(dock)
  const chat = useWatched(dock.chat(agent.id))
  const box = useRef<HTMLTextAreaElement>(null)
  const { models, usual } = offerOf(agent)
  const chosen = models.some((m) => m.id === chat.model) ? chat.model! : usual
  const model = models.length > 1 ? chosen : null
  // An answer to a question is a text, also for an agent that takes an object.
  const form = agent.fields.length > 0 && chat.last?.state !== "input_required"
  // An answer to a question goes to a tool or a node, which waits for a text.
  const takes = takesFiles(agent) && chat.last?.state !== "input_required"
  const picker = useRef<HTMLInputElement>(null)
  const [wrong, setWrong] = useState("")
  const [over, setOver] = useState(false)
  const attach = (more: File[]) => {
    if (!more.length) return
    const files = [...chat.files, ...more]
    const problem = wrongWith(agent, files, dock.fileBytes)
    setWrong(problem)
    if (!problem) chat.attach(files)
    box.current?.focus()
  }
  const send = () => {
    setWrong("")
    if (form && !chat.draft.trim()) chat.write("{}")
    void chat.send(undefined, model)
  }
  const run = dock.runs.find((r) => r.task === chat.task)
  const pace = run && dock.paceOf(run)
  const blocker = dock.questions.find(
    (q) => q.agent === agent.id && q.context !== chat.context
  )
  const queued =
    pace === "starting"
      ? "Starting the agent"
      : pace !== "queued"
        ? ""
        : blocker
          ? `Queued: “${lineOf(blocker.message)}” waits for an answer`
          : "Queued: the agent works on another message"
  return (
    <section aria-label="Chat" className="flex h-full min-h-0 flex-col">
      <header className="flex h-14 shrink-0 items-center justify-between gap-1 border-b px-4">
        <h2 className="flex-1 text-[15px] font-semibold">Chat</h2>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="New conversation"
          title="New conversation"
          disabled={chat.busy || (!chat.turns.length && !chat.loading)}
          onClick={() => {
            chat.restart()
            box.current?.focus()
          }}
        >
          <PlusIcon />
        </Button>
        {props.onHide && (
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Hide chat"
            title="Hide chat"
            onClick={props.onHide}
          >
            <XIcon />
          </Button>
        )}
      </header>
      <MessageScrollerProvider autoScroll>
        <MessageScroller className="flex-1">
          <MessageScrollerViewport>
            <MessageScrollerContent className="gap-4 p-4">
              {chat.problem && (
                <p role="alert" className="text-sm text-destructive">
                  {chat.problem}
                </p>
              )}
              {!chat.turns.length && !chat.problem && (
                <p className="text-sm text-muted-foreground">
                  {chat.loading
                    ? "Loading…"
                    : `Send a message to try ${agent.name}. ${
                        dock.hasPicture(agent)
                          ? "Its steps light up on the graph."
                          : "Its steps show under Work."
                      }`}
                </p>
              )}
              {chat.turns.flatMap((turn) => [
                <MessageScrollerItem
                  key={turn.id}
                  className="from-below"
                  messageId={turn.id}
                  scrollAnchor
                >
                  <Message align="end">
                    <MessageContent>
                      <Sent agent={agent} turn={turn} />
                      {turn.said && (
                        <Bubble>
                          <BubbleContent className="whitespace-pre-wrap">
                            <ObjectText text={turn.said}>
                              {turn.said}
                            </ObjectText>
                          </BubbleContent>
                        </Bubble>
                      )}
                    </MessageContent>
                  </Message>
                </MessageScrollerItem>,
                <MessageScrollerItem
                  key={`${turn.id} reply`}
                  messageId={`${turn.id} reply`}
                >
                  <Answer
                    turn={turn}
                    queued={turn === chat.last ? queued : ""}
                    agent={agent}
                    chat={chat}
                    onAnswer={(i) => {
                      if (model) chat.model = model
                      void chat.answer(i)
                      box.current?.focus()
                    }}
                  />
                </MessageScrollerItem>,
              ])}
            </MessageScrollerContent>
          </MessageScrollerViewport>
          <MessageScrollerButton />
        </MessageScroller>
      </MessageScrollerProvider>
      <form
        className="shrink-0 p-3 pt-0"
        onSubmit={(e) => {
          e.preventDefault()
          send()
        }}
      >
        {dock.unsaved(agent.id) && (
          <p className="from-below mb-2 text-xs text-warn">
            Runs the saved files.{" "}
            <a
              className="underline underline-offset-3"
              href={linkTo(agent.id, "code")}
            >
              Your changes
            </a>{" "}
            are not saved.
          </p>
        )}
        {wrong && (
          <p role="alert" className="from-below mb-2 text-xs text-destructive">
            {wrong}
          </p>
        )}
        <input
          ref={picker}
          type="file"
          multiple
          hidden
          accept={
            agent.files && !agent.files.any && !agent.files.text
              ? agent.files.types.join(",")
              : undefined
          }
          onChange={(e) => {
            attach([...(e.target.files ?? [])])
            e.target.value = "" // so that the same one can be chosen again
          }}
        />
        <InputGroup
          className={cn(
            "rounded-xl bg-board shadow-xs dark:bg-board",
            over && "border-ring ring-3 ring-ring/50"
          )}
          onDragOver={(e) => {
            if (!takes || !e.dataTransfer.types.includes("Files")) return
            e.preventDefault()
            setOver(true)
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            setOver(false)
            if (!takes || !e.dataTransfer.files.length) return
            e.preventDefault()
            attach([...e.dataTransfer.files])
          }}
          onPaste={(e) => {
            if (!takes || !e.clipboardData.files.length) return
            e.preventDefault()
            attach([...e.clipboardData.files])
          }}
        >
          {takes && (
            <Attached
              files={chat.files}
              onRemove={(at) => {
                setWrong("")
                chat.attach(chat.files.toSpliced(at, 1))
              }}
            />
          )}
          {form && (
            <div className="max-h-[45vh] w-full overflow-y-auto p-3">
              <ObjectForm
                key={chat.context}
                fields={agent.fields}
                value={chat.draft}
                onChange={(text) => chat.write(text)}
              />
            </div>
          )}
          <InputGroupTextarea
            ref={box}
            hidden={form}
            id="message"
            rows={2}
            aria-label="Message"
            placeholder={`Message ${agent.name}`}
            className={cn("max-h-48", form && "hidden")}
            value={chat.draft}
            onChange={(e) => chat.write(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing)
                return
              e.preventDefault()
              send()
            }}
          />
          <InputGroupAddon align="block-end">
            {takes && (
              <InputGroupButton
                size="icon-sm"
                aria-label="Add files"
                title="Add files"
                onClick={() => picker.current?.click()}
              >
                <PaperclipIcon />
              </InputGroupButton>
            )}
            {models.length > 1 && (
              <ModelPicker
                models={models}
                value={chosen}
                onChange={(id) => chat.choose(id)}
              />
            )}
            {chat.busy ? (
              <InputGroupButton
                variant="destructive"
                size="icon-sm"
                className="ml-auto"
                aria-label="Stop"
                title="Stop"
                disabled={!chat.task || chat.stopping}
                onClick={() => void chat.cancel()}
              >
                <SquareIcon />
              </InputGroupButton>
            ) : (
              <InputGroupButton
                type="submit"
                variant="default"
                size="icon-sm"
                className="ml-auto aria-disabled:opacity-50"
                aria-label="Send"
                aria-disabled={
                  (!form && !chat.draft.trim() && !chat.files.length) ||
                  chat.loading
                }
                title="Send"
              >
                <ArrowUpIcon />
              </InputGroupButton>
            )}
          </InputGroupAddon>
        </InputGroup>
      </form>
    </section>
  )
}

/** The files of a message. Those just sent are still here, and need not be loaded. */
function Sent({ agent, turn }: { agent: Agent; turn: Turn }) {
  const files = turn.files.filter((f) => f.by === "person")
  if (files.length) return <Files agent={agent.id} files={files} end />
  return <Attached files={turn.sending} />
}

export function Answer(props: {
  turn: Turn
  queued: string
  agent: Agent
  chat: Chat
  onAnswer: (index: number) => void
}) {
  const { turn, agent } = props
  const running = turn.state === "running"
  const now = useNow(running)
  const told = turn.steps.filter((s) => turn.told.includes(s.id))
  const took = turn.seconds ?? Math.max(0, now - turn.started)
  const { usage, spent, where } = turn
  return (
    <Message>
      <MessageContent>
        {told.length > 0 && <Told steps={told} running={running} />}
        {!told.length && running && !turn.answer && (
          <Marker role="status">
            <MarkerContent className="shimmer motion-reduce:shimmer-none">
              {props.queued || "Working"}
            </MarkerContent>
          </Marker>
        )}
        {turn.plan && turn.plan.length > 0 && <Plan entries={turn.plan} />}
        {turn.answer && (
          <ObjectText text={agent.returns.length ? turn.answer : ""}>
            <Reply text={turn.answer} />
          </ObjectText>
        )}
        <Files
          agent={agent.id}
          files={turn.files.filter((f) => f.by === "agent")}
        />
        {turn.question && turn.ask && turn.asked === "closed" ? (
          <TraceCollapsible>
            <TraceCollapsibleTrigger>
              <TraceLine>
                <TraceTitle className="text-muted-foreground">
                  Asked for permission:{" "}
                  {turn.ask.title || turn.ask.command || "see the question"}
                </TraceTitle>
              </TraceLine>
            </TraceCollapsibleTrigger>
            <TraceCollapsibleContent className="grid gap-2">
              <Wanted ask={turn.ask} />
            </TraceCollapsibleContent>
          </TraceCollapsible>
        ) : turn.question ? (
          <div className="from-below grid gap-3 rounded-lg border border-warn/60 bg-warn-wash p-3">
            {turn.ask ? (
              <Wanted ask={turn.ask} />
            ) : (
              <Reply text={turn.question} />
            )}
            {turn.ask && (
              <>
                <Changes
                  step={turn.steps.find((s) => s.id === turn.ask!.step)}
                />
                {turn.asked !== "closed" && (
                  <div
                    role="group"
                    aria-label="Answer"
                    className="flex flex-wrap gap-2"
                  >
                    {turn.ask.choices.map(({ name, kind }, i) => (
                      <Button
                        key={i}
                        size="sm"
                        variant={
                          kind === "allow_once"
                            ? "default"
                            : kind?.startsWith("reject")
                              ? "destructive"
                              : "outline"
                        }
                        disabled={turn.asked !== "open"}
                        onClick={() => props.onAnswer(i)}
                      >
                        {name}
                      </Button>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        ) : null}
        {turn.problem && (
          <p role="alert" className="text-destructive">
            {turn.problem}{" "}
            {where && (
              <a
                className="underline underline-offset-3"
                href={linkTo(
                  agent.id,
                  "code",
                  `${where.file}:${Math.round(where.line)}`
                )}
              >
                {where.file}:{Math.round(where.line)}
              </a>
            )}
          </p>
        )}
        <p className="text-xs text-muted-foreground tabular-nums">
          {turn.state === "cancelled" && "Stopped · "}
          {duration(took)}
          {usage && ` · ${tokens(usage)}`}
          {spent?.cost && ` · ${money(spent.cost)}`}
          {spent?.context &&
            ` · context ${Math.min(100, Math.round((100 * spent.context.used) / spent.context.size))}% full`}
        </p>
      </MessageContent>
    </Message>
  )
}

/** What a coding agent asks permission for. A command is shown as it is, in a box that scrolls when it is long. */
function Wanted({ ask }: { ask: Ask }) {
  if (typeof ask.title !== "string") return <Reply text={ask.text} /> // of an earlier version
  return (
    <div className="grid gap-2 text-sm">
      <p className="font-medium">{ask.text.split("\n")[0].replace(/:$/, "")}</p>
      {ask.title && <p className="wrap-anywhere">{ask.title}</p>}
      {ask.command && <Block>{ask.command}</Block>}
      {ask.paths?.map((path) => (
        <p
          key={path}
          className="font-mono text-xs wrap-anywhere text-muted-foreground"
        >
          {path}
        </p>
      ))}
    </div>
  )
}

/** The steps: open while the agent works, one line after that. */
function Told({ steps, running }: { steps: Turn["steps"]; running: boolean }) {
  if (running || steps.length < 4) return <Steps steps={steps} />
  const wrong = steps.filter((s) => s.state === "failed").length
  return (
    <TraceCollapsible>
      <TraceCollapsibleTrigger>
        <TraceLine>
          <TraceTitle className={cn(wrong && "text-destructive")}>
            {steps.length} steps{wrong ? `, ${wrong} failed` : ""}
          </TraceTitle>
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <Steps steps={steps} />
      </TraceCollapsibleContent>
    </TraceCollapsible>
  )
}
