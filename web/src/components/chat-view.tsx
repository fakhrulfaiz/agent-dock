import { ArrowUpIcon, PlusIcon, SquareIcon, XIcon } from "lucide-react"
import { useRef } from "react"

import { Reply } from "@/components/markdown"
import { ModelPicker } from "@/components/model-picker"
import { Changes, Plan, Steps } from "@/components/steps"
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
import type { Chat, Turn } from "@/lib/chat"
import { dock } from "@/lib/dock"
import { duration, useNow } from "@/lib/format"
import { linkTo } from "@/lib/route"
import type { Agent, Model } from "@/lib/types"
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
  const send = () => void chat.send(undefined, model)
  return (
    <section aria-label="Chat" className="flex h-full min-h-0 flex-col">
      <header className="flex h-11 shrink-0 items-center justify-between border-b px-3">
        <h2 className="flex-1 text-sm font-semibold">Chat</h2>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="New conversation"
          title="New conversation"
          disabled={chat.busy}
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
              {chat.turns.flatMap((turn) => [
                <MessageScrollerItem
                  key={turn.id}
                  messageId={turn.id}
                  scrollAnchor
                >
                  <Message align="end">
                    <MessageContent>
                      <Bubble>
                        <BubbleContent className="whitespace-pre-wrap">
                          {turn.said}
                        </BubbleContent>
                      </Bubble>
                    </MessageContent>
                  </Message>
                </MessageScrollerItem>,
                <MessageScrollerItem
                  key={`${turn.id} reply`}
                  messageId={`${turn.id} reply`}
                >
                  <Answer
                    turn={turn}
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
        <InputGroup>
          <InputGroupTextarea
            ref={box}
            rows={2}
            aria-label="Message"
            placeholder={`Message ${agent.name}`}
            className="max-h-48"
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
                className="ml-auto"
                aria-label="Send"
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

function Answer(props: {
  turn: Turn
  agent: Agent
  chat: Chat
  onAnswer: (index: number) => void
}) {
  const { turn, agent } = props
  const running = turn.state === "running"
  const now = useNow(running)
  const told = turn.steps.filter((s) => turn.told.includes(s.id))
  const took = turn.seconds ?? Math.max(0, now - turn.started)
  const { usage, where } = turn
  return (
    <Message>
      <MessageContent>
        {told.length > 0 && <Told steps={told} running={running} />}
        {!told.length && running && !turn.answer && (
          <Marker role="status">
            <MarkerContent className="shimmer motion-reduce:shimmer-none">
              Working
            </MarkerContent>
          </Marker>
        )}
        {turn.plan && turn.plan.length > 0 && <Plan entries={turn.plan} />}
        {turn.answer && <Reply text={turn.answer} />}
        {turn.question && (
          <div className="grid gap-3 rounded-lg border border-warn/40 bg-warn/8 p-3">
            <Reply text={turn.question} />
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
        )}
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
          {usage &&
            ` · ${usage.input_tokens} tokens in, ${usage.output_tokens} out`}
        </p>
      </MessageContent>
    </Message>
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
