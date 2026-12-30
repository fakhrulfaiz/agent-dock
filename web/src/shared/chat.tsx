import {
  ArrowUpIcon,
  PaperclipIcon,
  SquareIcon,
  SquarePenIcon,
  XIcon,
} from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"

import { Reply } from "@/components/markdown"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"
import {
  ask,
  fresh,
  keep,
  load,
  missed,
  newId,
  Refused,
  run,
  type Line,
  type Talk,
} from "./talk"

type About = { name: string; inside: boolean; files: boolean; app?: boolean }

const PICTURES = ["image/png", "image/jpeg", "image/gif", "image/webp"]

export function SharedChat() {
  const [about, setAbout] = useState<About | null>(null)
  const [problem, setProblem] = useState("")
  const look = useCallback(
    () =>
      ask("about")
        .then((said) => said.json())
        .then(
          (found: About) => {
            document.title = found.name
            setAbout(found)
          },
          (error: Refused) => setProblem(error.message)
        ),
    []
  )
  useEffect(() => void look(), [look])
  if (problem) return <Alone>{problem}</Alone>
  if (!about) return null
  return about.inside ? (
    <Chat about={about} onOut={() => void look()} />
  ) : (
    <Enter
      name={about.name}
      onIn={() => (about.app ? location.reload() : void look())}
    />
  )
}

const Alone = ({ children }: { children: React.ReactNode }) => (
  <main className="grid h-dvh place-items-center bg-background p-4">
    {children}
  </main>
)

function Enter({ name, onIn }: { name: string; onIn: () => void }) {
  const [password, setPassword] = useState("")
  const [problem, setProblem] = useState("")
  const [busy, setBusy] = useState(false)
  return (
    <Alone>
      <form
        className="grid w-full max-w-xs gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          setBusy(true)
          setProblem("")
          ask("enter", { password })
            .then(onIn, (error: Refused) => setProblem(error.message))
            .finally(() => setBusy(false))
        }}
      >
        <h1 className="text-lg font-semibold wrap-anywhere">{name}</h1>
        <Input
          type="password"
          autoFocus
          required
          aria-label="Password"
          placeholder="Password"
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        {problem && (
          <p role="alert" className="text-sm text-destructive">
            {problem}
          </p>
        )}
        <Button type="submit" disabled={busy}>
          Open
        </Button>
      </form>
    </Alone>
  )
}

function Chat({ about, onOut }: { about: About; onOut: () => void }) {
  const [talk, setTalk] = useState<Talk>(load)
  const [typed, setTyped] = useState("")
  const [files, setFiles] = useState<File[]>([])
  const picker = useRef<HTMLInputElement>(null)
  const end = useRef<HTMLDivElement>(null)
  const going = useRef<AbortController | null>(null)
  useEffect(() => keep(talk), [talk])
  const last = talk.lines.at(-1)
  useEffect(() => {
    // Not returned: in some browsers it gives a promise.
    void end.current?.scrollIntoView({ block: "end" })
  }, [talk.lines.length, last?.text, talk.running])

  const follow = useCallback(
    (work: (signal: AbortSignal) => Promise<unknown>) => {
      going.current?.abort()
      const control = (going.current = new AbortController())
      work(control.signal)
        .catch((error: Refused) => {
          if (control.signal.aborted) return
          if (error.status === 401) return onOut()
          setTalk((now) => ({
            ...now,
            lines: [
              ...now.lines,
              { id: newId(), role: "problem", text: error.message },
            ],
          }))
        })
        .finally(() => {
          if (!control.signal.aborted)
            setTalk((now) => ({ ...now, running: false }))
        })
    },
    [onOut]
  )
  const change = useCallback(
    (how: (now: Talk) => Talk) => setTalk((now) => how(now)),
    []
  )
  const thread = talk.thread
  // Only for what was running before this page was opened.
  const [before] = useState(talk.running)
  useEffect(() => {
    if (before) follow((signal) => missed(thread, change, signal))
    return () => going.current?.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const send = (words: string) => {
    const text = words.trim()
    if (talk.running || (!text && !files.length)) return
    const id = newId()
    const answers = talk.question?.id
    const sent = { id, text, files, answers }
    setTalk({
      ...talk,
      question: null,
      running: true,
      lines: [
        ...talk.lines,
        {
          id,
          role: "user",
          text: [text, ...files.map((file) => file.name)]
            .filter(Boolean)
            .join("\n"),
        },
      ],
    })
    setTyped("")
    setFiles([])
    follow((signal) =>
      run(thread, sent, (how) => !signal.aborted && change(how), signal)
    )
  }
  const choices = talk.question?.choices ?? []
  return (
    <div className="mx-auto flex h-dvh max-w-3xl flex-col bg-background">
      <header className="flex h-12 shrink-0 items-center gap-2 px-4">
        <h1 className="min-w-0 flex-1 truncate font-semibold">{about.name}</h1>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="New chat"
          title="New chat"
          disabled={!talk.lines.length}
          onClick={() => {
            going.current?.abort()
            if (talk.running)
              void ask("stop", { conversation: thread }).catch(() => {})
            setTalk(fresh())
          }}
        >
          <SquarePenIcon />
        </Button>
      </header>
      <main className="min-h-0 flex-1 overflow-y-auto px-4">
        <ol aria-live="polite" className="grid gap-4 py-4">
          {talk.lines.map((line) => (
            <Said key={line.id} line={line} />
          ))}
        </ol>
        {talk.running && last?.role !== "assistant" && (
          <p role="status" className="pb-4 text-sm text-muted-foreground">
            Working…
          </p>
        )}
        <div ref={end} />
      </main>
      <form
        className="shrink-0 px-4 pt-2 pb-[max(1rem,env(safe-area-inset-bottom))]"
        onSubmit={(event) => {
          event.preventDefault()
          send(typed)
        }}
      >
        {choices.length > 0 && (
          <div className="flex flex-wrap gap-2 pb-2">
            {choices.map((choice) => (
              <Button
                key={choice}
                type="button"
                variant="outline"
                className="h-auto min-h-8 whitespace-normal"
                onClick={() => send(choice)}
              >
                {choice}
              </Button>
            ))}
          </div>
        )}
        {files.length > 0 && (
          <ul className="flex flex-wrap gap-2 pb-2">
            {files.map((file, i) => (
              <li
                key={i}
                className="flex items-center gap-1 rounded-md bg-field pl-2 text-sm"
              >
                <span className="max-w-48 truncate">{file.name}</span>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Remove ${file.name}`}
                  onClick={() => setFiles(files.filter((one) => one !== file))}
                >
                  <XIcon />
                </Button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex items-end gap-2">
          {about.files && !talk.question && (
            <>
              <input
                ref={picker}
                type="file"
                multiple
                hidden
                onChange={(event) => {
                  setFiles([...files, ...(event.target.files ?? [])])
                  event.target.value = ""
                }}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Add files"
                title="Add files"
                onClick={() => picker.current?.click()}
              >
                <PaperclipIcon />
              </Button>
            </>
          )}
          <Textarea
            aria-label={talk.question ? "Your answer" : "Message"}
            placeholder={talk.question ? "Your answer" : "Message"}
            rows={1}
            className="max-h-48 min-h-10 resize-none"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => {
              if (
                event.key !== "Enter" ||
                event.shiftKey ||
                event.nativeEvent.isComposing
              )
                return
              event.preventDefault()
              send(typed)
            }}
          />
          {talk.running ? (
            <Button
              type="button"
              variant="outline"
              size="icon"
              aria-label="Stop"
              title="Stop"
              onClick={() =>
                void ask("stop", { conversation: thread }).catch(() => {})
              }
            >
              <SquareIcon />
            </Button>
          ) : (
            <Button
              type="submit"
              size="icon"
              aria-label="Send"
              title="Send"
              disabled={!typed.trim() && !files.length}
            >
              <ArrowUpIcon />
            </Button>
          )}
        </div>
      </form>
    </div>
  )
}

function Said({ line }: { line: Line }) {
  if (line.file)
    return (
      <li>
        <a
          href={line.file.address}
          download={line.file.name}
          className="text-sm text-primary underline underline-offset-3"
        >
          {PICTURES.includes(line.file.type) ? (
            <img
              src={line.file.address}
              alt={line.file.name}
              className="max-h-96 rounded-lg"
            />
          ) : (
            line.file.name
          )}
        </a>
      </li>
    )
  if (line.role === "assistant")
    return (
      <li className="min-w-0">
        <Reply text={line.text} />
      </li>
    )
  return (
    <li
      className={cn(
        "wrap-anywhere whitespace-pre-wrap",
        line.role === "user"
          ? "max-w-[85%] justify-self-end rounded-2xl bg-secondary px-3.5 py-2"
          : "text-sm text-destructive"
      )}
    >
      {line.text}
    </li>
  )
}
