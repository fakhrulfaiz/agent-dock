import {
  ArrowUpIcon,
  BracesIcon,
  CheckIcon,
  CopyIcon,
  PaperclipIcon,
  PlusIcon,
  SquareIcon,
  XIcon,
} from "lucide-react"
import { useRef, useState } from "react"

import { useAttaching } from "@/components/attaching"
import { isChoice } from "@/lib/progress"
import { RepairButton } from "@/components/run-actions"
import { Attached, Files, Written } from "@/components/attachments"
import { Reply } from "@/components/markdown"
import { Queue } from "@/components/queue"
import { ModelPicker } from "@/components/model-picker"
import { ObjectForm, ObjectText } from "@/components/object-form"
import { isForm, PlanText, QuestionForm } from "@/components/question"
import { Block, Changes, isInside, Plan, Steps } from "@/components/steps"
import { useTypingMenu } from "@/components/typing-menu"
import { EffortPicker } from "@/components/effort-picker"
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
import { takesFiles } from "@/lib/attachments"
import { lineOf } from "@/lib/objects"
import type { Chat, Turn } from "@/lib/chat"
import { dock } from "@/lib/dock"
import { duration, money, tokens, useNow } from "@/lib/format"
import { linkTo } from "@/lib/route"
import type { Agent, Ask, Model } from "@/lib/types"
import { cn } from "@/lib/utils"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { ValueEditor } from "@/components/value-editor"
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
  const look = dock.look(agent.id)?.inside
  const { models, usual } = offerOf(agent)
  const chosen = models.some((m) => m.id === chat.model) ? chat.model! : usual
  const model = models.length > 1 ? chosen : null
  // An answer to a question is a text, also for an agent that takes an object.
  const form = agent.fields.length > 0 && chat.last?.state !== "input_required"
  // An answer to a question goes to a tool or a node, which waits for a text.
  const takes = takesFiles(agent) && chat.last?.state !== "input_required"
  const adding = useAttaching({ chat, to: agent, takes, box })
  const typing = useTypingMenu({
    box,
    draft: chat.draft,
    write: (text) => chat.write(text),
    commands: look?.commands ?? [],
  })
  const send = () => {
    adding.forget()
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
      <header className="flex h-12 shrink-0 items-center justify-between gap-1 px-4">
        <span className="flex-1 text-sm font-medium text-muted-foreground">
          Chat
        </span>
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
                  {chat.loading ? "Loading…" : `Try ${agent.name}`}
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
                      <Sent chat={chat} turn={turn} />
                      {turn.said && (
                        <Bubble>
                          <BubbleContent className="whitespace-pre-wrap">
                            <ObjectText text={turn.said}>
                              {turn.said}
                            </ObjectText>
                          </BubbleContent>
                        </Bubble>
                      )}
                      {turn.from?.run && (
                        <a
                          className="px-3 text-xs text-muted-foreground underline-offset-3 hover:underline"
                          href={linkTo(agent.id, "runs", turn.from.run)}
                        >
                          {turn.from.only
                            ? `With the state before ${turn.from.step} in an earlier run`
                            : turn.from.changed
                              ? `Goes on after ${turn.from.step}, with ${turn.from.changed.join(", ")} changed`
                              : `Runs again from step ${turn.from.step}`}
                        </a>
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
                      void chat.answer(i, model ?? chat.model)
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
        {adding.wrong && (
          <p role="alert" className="from-below mb-2 text-xs text-destructive">
            {adding.wrong}
          </p>
        )}
        {adding.picker}
        <Queue chat={chat} box={box} />
        {(look?.commands?.length ?? 0) > 0 && typing.menu && (
          <div className="mb-2">{typing.menu}</div>
        )}
        <InputGroup
          className={cn(
            "rounded-xl shadow-soft",
            adding.over && "border-ring ring-3 ring-ring/50"
          )}
          {...adding.target}
        >
          {takes && <Attached files={chat.files} onRemove={adding.remove} />}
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
            placeholder={
              agent.state === "new"
                ? dock.look(agent.id)?.inside?.waits
                  ? "Install its big download first"
                  : "Set it up first"
                : `Message ${agent.name}`
            }
            disabled={agent.state === "new"}
            className={cn("max-h-48", form && "hidden")}
            value={chat.draft}
            onChange={(e) => {
              chat.write(e.target.value)
              typing.onSelect()
            }}
            onSelect={typing.onSelect}
            onKeyDown={(e) => {
              if (look?.commands?.length && typing.onKeyDown(e)) return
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
                onClick={adding.choose}
              >
                <PaperclipIcon />
              </InputGroupButton>
            )}
            {!form &&
              chat.last?.state !== "input_required" &&
              (look?.more?.length ?? 0) > 0 && (
                <MoreInput
                  key={chat.context}
                  chat={chat}
                  fields={look!.more!}
                />
              )}
            {models.length > 1 && (
              <ModelPicker
                models={models}
                value={chosen}
                onChange={(id) => chat.choose(id)}
              />
            )}
            <EffortPicker
              chat={chat}
              efforts={look?.efforts ?? []}
              usual={look?.effort}
            />
            {chat.busy && (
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
            )}
            {(!chat.busy || chat.draft.trim() || chat.files.length > 0) && (
              <InputGroupButton
                type="submit"
                variant="default"
                size="icon-sm"
                className={cn(!chat.busy && "ml-auto")}
                aria-label={chat.busy ? "Send when it is done" : "Send"}
                disabled={!form && !chat.draft.trim() && !chat.files.length}
                aria-disabled={chat.loading || undefined}
                title={chat.busy ? "Send when it is done" : "Send"}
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

/** Other fields of the state that a run begins with. */
function MoreInput(props: {
  chat: Chat
  fields: { name: string; type: string }[]
}) {
  const { chat, fields } = props
  const filled = Object.keys(chat.more).length
  return (
    <Popover>
      <PopoverTrigger
        render={
          <InputGroupButton
            size={filled ? "sm" : "icon-sm"}
            aria-label="More input"
            title="Fill in other fields of the state"
          />
        }
      >
        <BracesIcon /> {filled > 0 && filled}
      </PopoverTrigger>
      <PopoverContent
        align="start"
        side="top"
        className="max-h-[60vh] w-88 max-w-[calc(100vw-2rem)] gap-3 overflow-y-auto"
      >
        {fields.map(({ name, type }) => (
          <div key={name} className="grid gap-1">
            <div className="flex items-baseline gap-2 text-xs">
              <span className="font-mono">{name}</span>
              <span className="min-w-0 truncate text-muted-foreground">
                {type}
              </span>
            </div>
            <ValueEditor
              label={name}
              type={type}
              value={
                chat.more[name]?.is ?? (/^str\b/.test(type) ? "" : undefined)
              }
              onChange={(one) => chat.fill(name, one?.is === "" ? null : one)}
            />
          </div>
        ))}
      </PopoverContent>
    </Popover>
  )
}

/** The files of a message. Those just sent are still here, and need not be loaded. */
export function Sent({ chat, turn }: { chat: Chat; turn: Turn }) {
  const files = turn.files.filter((f) => f.by === "person")
  if (files.length) return <Files agent={chat.agent} files={files} end />
  return <Attached files={turn.sending} />
}

export function Answer(props: {
  turn: Turn
  queued: string
  agent: Agent
  chat: Chat
  onAnswer: (given: number | string) => void
}) {
  const { turn, agent } = props
  const running = turn.state === "running"
  const now = useNow(running)
  const told = turn.steps.filter((s) => turn.told.includes(s.id))
  const took = turn.seconds ?? Math.max(0, now - turn.started)
  const { usage, spent, where } = turn
  // Text and steps in the order in which they came, when the agent tells that.
  const ordered = told.some((s) => s.at !== undefined)
  return (
    <Message>
      <MessageContent>
        {!ordered && told.length > 0 && (
          <Told steps={told} all={turn.steps} running={running} />
        )}
        {turn.thoughts && (
          <TraceCollapsible>
            <TraceCollapsibleTrigger>
              <TraceLine>
                <TraceTitle
                  className={cn(
                    "text-muted-foreground",
                    running &&
                      turn.thinking &&
                      "shimmer motion-reduce:shimmer-none"
                  )}
                >
                  {running && turn.thinking ? "Thinking" : "Thoughts"}
                </TraceTitle>
              </TraceLine>
            </TraceCollapsibleTrigger>
            <TraceCollapsibleContent>
              <p className="max-h-72 overflow-y-auto text-xs whitespace-pre-wrap text-muted-foreground">
                {turn.thoughts}
              </p>
            </TraceCollapsibleContent>
          </TraceCollapsible>
        )}
        {!told.length && running && !turn.answer && !turn.thoughts && (
          <Marker role="status">
            <MarkerContent className="shimmer motion-reduce:shimmer-none">
              {props.queued || "Working"}
            </MarkerContent>
          </Marker>
        )}
        {turn.plan && turn.plan.length > 0 && <Plan entries={turn.plan} />}
        {ordered &&
          inOrder(turn.answer, told).map((part, i, parts) =>
            typeof part === "string" ? (
              <Reply key={i} text={part} />
            ) : (
              <Told
                key={i}
                steps={part}
                all={turn.steps}
                running={running && i === parts.length - 1}
              />
            )
          )}
        {!ordered && turn.answer && (
          <ObjectText
            text={agent.returns.length || turn.from?.only ? turn.answer : ""}
          >
            <Reply text={turn.answer} />
          </ObjectText>
        )}
        <Files
          agent={props.chat.agent}
          files={turn.files.filter((f) => f.by === "agent")}
        />
        <Written
          agent={props.chat.agent}
          files={turn.files.filter((f) => f.by === "code")}
        />
        {turn.question && turn.ask && turn.asked === "closed" ? (
          <TraceCollapsible>
            <TraceCollapsibleTrigger>
              <TraceLine>
                <TraceTitle className="text-muted-foreground">
                  {turn.ask.plan !== undefined
                    ? "Planned"
                    : turn.ask.title === undefined
                      ? `Asked: ${turn.ask.text.trim().split("\n")[0]}`
                      : `Asked for permission: ${turn.ask.title || turn.ask.command || "see the question"}`}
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
                {turn.asked !== "closed" && isForm(turn.ask) && (
                  <QuestionForm
                    key={turn.id}
                    ask={turn.ask}
                    disabled={turn.asked !== "open"}
                    onAnswer={props.onAnswer}
                  />
                )}
                {turn.asked !== "closed" && !isForm(turn.ask) && (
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
                    {turn.ask.paused && turn.steps.length > 0 && (
                      <Button
                        size="sm"
                        variant="outline"
                        nativeButton={false}
                        title="Look at the state here, and change it"
                        render={
                          <a
                            href={linkTo(
                              agent.id,
                              "runs",
                              turn.task ?? turn.id
                            )}
                          />
                        }
                      >
                        <BracesIcon /> State
                      </Button>
                    )}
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
        {turn.problem &&
          turn.state === "failed" &&
          props.chat.agent === agent.id &&
          dock.canEdit &&
          dock.kindOf(agent).code !== false && (
            <div className="flex flex-wrap items-center gap-2">
              <RepairButton agent={agent} run={{ id: turn.task ?? turn.id }} />
            </div>
          )}
        <Spent
          copy={turn.state === "completed" ? turn.answer : ""}
          words={[
            turn.state === "cancelled" && "Stopped",
            duration(took),
            spent?.cost && money(spent.cost),
          ]}
          full={
            spent?.context
              ? Math.min(
                  100,
                  Math.round((100 * spent.context.used) / spent.context.size)
                )
              : null
          }
          more={usage ? tokens(usage) : ""}
        />
      </MessageContent>
    </Message>
  )
}

/** What a reply took, in a few words. The tokens show on a press: most are the same text, read again at each step. */
function Spent(props: {
  words: (string | false | null | undefined)[]
  full: number | null // of its conversation, in percent
  more: string
  copy: string // the reply
}) {
  const { full, more } = props
  const line = (
    <>
      {props.words.filter(Boolean).join(" · ")}
      {full !== null && (
        <span className={cn(full >= 80 && "text-warn")}>
          {" "}
          · context {full}%
        </span>
      )}
    </>
  )
  const look = "text-xs text-muted-foreground tabular-nums"
  const copy = props.copy && <CopyReply text={props.copy} />
  if (!more)
    return (
      <div className={cn(look, "flex items-center gap-1")}>
        <p>{line}</p>
        {copy}
      </div>
    )
  return (
    <div className="flex items-start gap-1">
      <details className={cn(look, "py-1")}>
        <summary
          title="Tokens"
          className="w-fit cursor-pointer list-none rounded-sm outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden"
        >
          {line}
        </summary>
        {more}
      </details>
      {copy}
    </div>
  )
}

function CopyReply({ text }: { text: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle")
  return (
    <Button
      variant="ghost"
      size="icon-xs"
      className="text-muted-foreground"
      aria-label={
        state === "copied"
          ? "Copied"
          : state === "failed"
            ? "Could not copy"
            : "Copy the reply"
      }
      title={state === "failed" ? "Could not copy" : "Copy the reply"}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text)
          setState("copied")
          setTimeout(() => setState("idle"), 1500)
        } catch {
          setState("failed")
          setTimeout(() => setState("idle"), 2000)
        }
      }}
    >
      {state === "copied" ? <CheckIcon /> : <CopyIcon />}
    </Button>
  )
}

/** The reply in pieces, with the steps where they began. Places are counted in whole characters, as Python does. */
function inOrder(answer: string, steps: Turn["steps"]) {
  const letters = Array.from(answer)
  const parts: (string | Turn["steps"])[] = []
  let done = 0
  for (const step of steps) {
    const at = Math.max(done, Math.min(step.at ?? done, letters.length))
    const text = letters.slice(done, at).join("")
    done = at
    if (text.trim()) parts.push(text)
    const last = parts.at(-1)
    if (Array.isArray(last)) last.push(step)
    else parts.push([step])
  }
  const rest = letters.slice(done).join("")
  if (rest.trim()) parts.push(rest)
  return parts
}

/** What a coding agent asks permission for. A command is shown as it is, in a box that scrolls when it is long. */
function Wanted({ ask }: { ask: Ask }) {
  if (ask.plan !== undefined) return <PlanText text={ask.plan} />
  if (typeof ask.title !== "string") return <Reply text={ask.text} /> // a question of an agent's own code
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
function Told(props: {
  steps: Turn["steps"]
  all: Turn["steps"] // with those of subagents
  running: boolean
}) {
  const { steps, running } = props
  const all = [...steps, ...props.all.filter(isInside)]
  if (running || steps.length < 4) return <Steps steps={steps} all={all} />
  const wrong = steps.filter((s) => s.state === "failed").length
  return (
    <TraceCollapsible>
      <TraceCollapsibleTrigger>
        <TraceLine>
          <TraceTitle className={cn(wrong && "text-destructive")}>
            {[
              `${steps.length} steps${wrong ? `, ${wrong} failed` : ""}`,
              ...steps
                .filter((s) => isChoice(s) && s.name !== "Chose to end")
                .map((s) => s.name),
            ].join(" · ")}
          </TraceTitle>
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <Steps steps={steps} all={all} />
      </TraceCollapsibleContent>
    </TraceCollapsible>
  )
}
