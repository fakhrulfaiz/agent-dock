import { PlusIcon, Trash2Icon } from "lucide-react"
import { useCallback, useEffect, useState } from "react"

import { Editor } from "@/components/code"
import { Quiet } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ApiError, filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import { loadFile } from "@/lib/files"
import { go, linkTo } from "@/lib/route"
import type { Agent } from "@/lib/types"
import { cn } from "@/lib/utils"
import { useWatched } from "@/lib/watched"

const filesOf = async (id: string) =>
  (await get<{ files: { path: string }[] }>(of(id, "/files"))).files.map(
    (f) => f.path
  )

export function CodeTab({ agent, rest }: { agent: Agent; rest: string }) {
  useWatched(dock)
  const { id, version } = agent
  const [files, setFiles] = useState<string[] | null>(null)
  const [problem, setProblem] = useState("")
  const list = async () => setFiles(await filesOf(id))
  useEffect(() => {
    let current = true
    filesOf(id).then(
      (found) => current && setFiles(found),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [id, version])

  const main = dock.kindOf(agent).file ?? "agent.yaml"
  const [, wanted, line] = rest.match(/^(.*?)(?::(\d+))?$/)!
  const open = wanted || (files?.includes(main) ? main : "agent.yaml")
  if (problem) return <Quiet>{problem}</Quiet>
  if (!files) return <Quiet>Loading…</Quiet>
  return (
    <div className="flex h-full min-h-0 max-[560px]:flex-col">
      <div className="flex w-48 shrink-0 flex-col gap-1 overflow-y-auto border-r p-2 max-[560px]:max-h-36 max-[560px]:w-full max-[560px]:border-r-0 max-[560px]:border-b">
        <ul>
          {files.map((path) => {
            const draft = dock.drafts.get(`${id} ${path}`)
            const changed = draft && draft.text !== draft.saved
            return (
              <li key={path}>
                <a
                  href={linkTo(id, "code", path)}
                  aria-current={path === open ? "true" : undefined}
                  className={cn(
                    "flex min-h-6 items-center justify-between gap-1 rounded-md px-2 py-1 text-xs hover:bg-muted",
                    path === open && "bg-accent font-medium"
                  )}
                >
                  <span className="wrap-anywhere">{path}</span>
                  {changed && (
                    <span className="text-warn" title="Not saved">
                      ●<span className="sr-only"> not saved</span>
                    </span>
                  )}
                </a>
              </li>
            )
          })}
        </ul>
        {dock.canEdit && (
          <NewFile
            onMade={async (path) => {
              await dock.refresh()
              await list()
              go(linkTo(id, "code", path))
            }}
            id={id}
          />
        )}
      </div>
      <File
        key={open}
        agent={agent}
        path={open}
        line={line ? Number(line) : null}
        onRemoved={async () => {
          await dock.refresh()
          await list()
          go(linkTo(id, "code"))
        }}
      />
    </div>
  )
}

function NewFile(props: {
  id: string
  onMade: (path: string) => Promise<void>
}) {
  const [path, setPath] = useState<string | null>(null)
  const [problem, setProblem] = useState("")
  if (path === null)
    return (
      <Button
        variant="ghost"
        size="sm"
        className="justify-start text-muted-foreground"
        onClick={() => setPath("")}
      >
        <PlusIcon /> New file
      </Button>
    )
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault()
        const name = path.trim()
        try {
          await send("PUT", filePath(props.id, name), {
            text: "",
            version: null,
          })
          setPath(null)
          setProblem("")
          await props.onMade(name)
        } catch (error) {
          setProblem(messageOf(error))
        }
      }}
    >
      <Input
        autoFocus
        required
        aria-label="File name"
        placeholder="notes.md"
        className="font-mono text-xs"
        value={path}
        onChange={(e) => setPath(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") setPath(null)
        }}
      />
      {problem && (
        <p role="alert" className="mt-1 text-xs text-destructive">
          {problem}
        </p>
      )}
    </form>
  )
}

type Note =
  | { kind: "problem"; words: string }
  | { kind: "conflict"; words: string; version?: string }
  | { kind: "delete" }
  | { kind: "saved" }

function File(props: {
  agent: Agent
  path: string
  line: number | null
  onRemoved: () => Promise<void>
}) {
  const { agent, path } = props
  const { id } = agent
  const key = `${id} ${path}`
  const { canEdit, drafts } = dock
  const draft = drafts.get(key)
  const [note, setNote] = useState<Note | null>(null)
  const [saving, setSaving] = useState(false)

  const load = useCallback(
    () =>
      loadFile(id, path).then(
        (fresh) => dock.edit(key, fresh),
        (error) => setNote({ kind: "problem", words: messageOf(error) })
      ),
    [id, path, key]
  )
  // Asked again when the files change outside this page, unless something is typed here.
  useEffect(() => {
    const typed = () => {
      const known = drafts.get(key)
      return known && known.text !== known.saved
    }
    if (typed()) return
    loadFile(id, path).then(
      (fresh) => {
        if (!typed()) dock.edit(key, fresh)
      },
      (error) => setNote({ kind: "problem", words: messageOf(error) })
    )
  }, [drafts, id, path, key, agent.version])

  const changed = Boolean(draft && draft.text !== draft.saved)
  const save = async (version = draft?.version) => {
    if (!draft || !changed || saving) return
    const { text } = draft
    setSaving(true)
    try {
      const saved = await send<{ version: string }>("PUT", filePath(id, path), {
        text: draft.windows ? text.replaceAll("\n", "\r\n") : text,
        version,
      })
      dock.edit(key, { saved: text, version: saved.version })
      setNote({ kind: "saved" })
      await dock.refresh()
    } catch (error) {
      const words = messageOf(error)
      if (error instanceof ApiError && error.status === 409)
        setNote({ kind: "conflict", words, version: error.version })
      else setNote({ kind: "problem", words })
    }
    setSaving(false)
  }
  const remove = async () => {
    try {
      await send("DELETE", filePath(id, path), { version: draft?.version })
      drafts.delete(key)
      await props.onRemoved()
    } catch (error) {
      setNote({ kind: "problem", words: messageOf(error) })
    }
  }

  return (
    <div className="flex min-w-0 flex-1 flex-col">
      <div className="flex h-10 shrink-0 items-center gap-2 border-b px-3">
        <span className="min-w-0 flex-1 truncate font-mono text-xs">
          {path}
        </span>
        {note?.kind === "saved" && !changed && (
          <span role="status" className="fades text-xs text-ok">
            Saved
          </span>
        )}
        {!canEdit && (
          <span className="text-xs text-muted-foreground">Read only</span>
        )}
        {canEdit && path !== "agent.yaml" && draft && (
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Delete file"
            title="Delete file"
            onClick={() => setNote({ kind: "delete" })}
          >
            <Trash2Icon />
          </Button>
        )}
        {canEdit && (
          <Button
            size="sm"
            disabled={!changed || saving}
            onClick={() => void save()}
          >
            Save
          </Button>
        )}
      </div>
      {note && note.kind !== "saved" && (
        <div
          role="alert"
          className="from-below flex flex-wrap items-center gap-2 border-b bg-muted px-3 py-1.5 text-sm"
        >
          {note.kind === "delete" && (
            <>
              <span>Move {path} to the trash folder?</span>
              <Button
                variant="destructive"
                size="sm"
                onClick={() => void remove()}
              >
                Delete
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setNote(null)}>
                Keep
              </Button>
            </>
          )}
          {"words" in note && (
            <span className="text-destructive">{note.words}</span>
          )}
          {note.kind === "conflict" && (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setNote(null)
                  void load()
                }}
              >
                Load new version
              </Button>
              {note.version && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void save(note.version)}
                >
                  Overwrite
                </Button>
              )}
            </>
          )}
        </div>
      )}
      {draft ? (
        <Editor
          path={path}
          text={draft.text}
          line={props.line}
          readOnly={!canEdit}
          onChange={(text) => dock.edit(key, { text })}
          onSave={() => void save()}
        />
      ) : (
        !note && <Quiet>Loading…</Quiet>
      )}
    </div>
  )
}
