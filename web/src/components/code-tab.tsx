import {
  CodeIcon,
  DiffIcon,
  FilePlusIcon,
  ImageIcon,
  PanelLeftIcon,
  Trash2Icon,
} from "lucide-react"
import { useCallback, useEffect, useMemo, useState } from "react"

import { Editor } from "@/components/code-editor"
import { FileTree } from "@/components/file-tree"
import { Quiet } from "@/components/form"
import { PictureView } from "@/components/picture-view"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ApiError, filePath, get, messageOf, of, send } from "@/lib/api"
import { dock, kept } from "@/lib/dock"
import { loadFile } from "@/lib/files"
import { go, linkTo } from "@/lib/route"
import { askAbout, knownOf, marksOf, spotsOf } from "@/lib/insight"
import type { Agent } from "@/lib/types"
import { useWatched } from "@/lib/watched"

const PICTURE = /\.(png|jpe?g|gif|webp|avif|bmp|ico|svg)$/i
const MAC = /Mac|iPhone|iPad/.test(navigator.platform)

const filesOf = async (id: string) =>
  (await get<{ files: { path: string }[] }>(of(id, "/files"))).files.map(
    (f) => f.path
  )

export function CodeTab({ agent, rest }: { agent: Agent; rest: string }) {
  useWatched(dock)
  const { id, version } = agent
  const [files, setFiles] = useState<string[] | null>(null)
  const [problem, setProblem] = useState("")
  const [making, setMaking] = useState<string | null>(null) // the path of a new file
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

  // As in other editors: Ctrl+B, or Cmd+B on a Mac.
  const [tree, setTree] = useState(() => kept.get("files") !== "shut")
  const turn = useCallback((shown: boolean) => {
    kept.set("files", shown ? "open" : "shut")
    setTree(shown)
  }, [])
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "b" || e.shiftKey || e.altKey) return
      if (!(MAC ? e.metaKey && !e.ctrlKey : e.ctrlKey && !e.metaKey)) return
      e.preventDefault()
      turn(!tree)
    }
    window.addEventListener("keydown", press)
    return () => window.removeEventListener("keydown", press)
  }, [tree, turn])

  const main = dock.kindOf(agent).file ?? "agent.yaml"
  const [, wanted, line] = rest.match(/^(.*?)(?::(\d+))?$/)!
  const open = wanted || (files?.includes(main) ? main : "agent.yaml")
  if (problem) return <Quiet>{problem}</Quiet>
  if (!files) return <Quiet>Loading…</Quiet>
  return (
    <div className="flex h-full min-h-0 max-[560px]:flex-col">
      <div
        id="files"
        hidden={!tree}
        className="flex w-56 shrink-0 flex-col gap-1 overflow-y-auto border-r p-2 max-[560px]:max-h-40 max-[560px]:w-full max-[560px]:border-r-0 max-[560px]:border-b [&[hidden]]:hidden"
      >
        {dock.canEdit && (
          <NewFile
            id={id}
            path={making}
            onPath={setMaking}
            onMade={async (path) => {
              await dock.refresh()
              await list()
              go(linkTo(id, "code", path))
            }}
          />
        )}
        <FileTree
          agent={id}
          files={files}
          open={open}
          unsaved={(path) => {
            const draft = dock.drafts.get(`${id} ${path}`)
            return Boolean(draft && draft.text !== draft.saved)
          }}
          onNew={dock.canEdit ? setMaking : undefined}
        />
      </div>
      <File
        key={open}
        agent={agent}
        path={open}
        line={line ? Number(line) : null}
        tree={tree}
        onTree={() => turn(!tree)}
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
  path: string | null
  onPath: (path: string | null) => void
  onMade: (path: string) => Promise<void>
}) {
  const { path, onPath: setPath } = props
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState("")
  if (path === null)
    return (
      <Button
        title="New file"
        aria-label="New file"
        variant="ghost"
        size="icon-sm"
        className="justify-start text-muted-foreground"
        onClick={() => setPath("")}
      >
        <FilePlusIcon />
      </Button>
    )
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault()
        if (busy) return
        const name = path.trim()
        setBusy(true)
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
        setBusy(false)
      }}
    >
      <Input
        autoFocus
        required
        disabled={busy}
        aria-label="File name, with its folder"
        placeholder="folder/notes.md"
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
  | { kind: "conflict"; words: string; version?: string; disk?: string }
  | { kind: "delete" }
  | { kind: "saved" }

function File(props: {
  agent: Agent
  path: string
  line: number | null
  tree: boolean
  onTree: () => void
  onRemoved: () => Promise<void>
}) {
  const { agent, path } = props
  const { id } = agent
  const key = `${id} ${path}`
  const { canEdit, drafts } = dock
  const picture = PICTURE.test(path)
  const drawn = /\.svg$/i.test(path) // a picture that is text too
  const text = !picture || drawn
  const [seen, setSeen] = useState(picture && !(drawn && props.line))
  const draft = drafts.get(key)
  const [note, setNote] = useState<Note | null>(null)
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [comparing, setComparing] = useState(false)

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
    if (!text) return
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
  }, [drafts, id, path, key, text, agent.version])

  // What the picture and the last run say about this file.
  useEffect(() => {
    void dock.open(id)
    if (canEdit && dock.kindOf(agent).picture) void dock.offers(id)
  }, [id, agent, canEdit])
  const inside = dock.look(id)?.inside
  const offers = dock.bench(id)?.offers
  const pinned = dock.pinned.get(id)
  const spots = useMemo(() => spotsOf(id, path, inside), [id, path, inside])
  const known = useMemo(() => knownOf(inside, offers), [inside, offers])
  const marks = useMemo(
    () => marksOf(path, inside, pinned),
    [path, inside, pinned]
  )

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
      if (error instanceof ApiError && error.status === 409) {
        let disk: string | undefined
        try {
          disk = (await loadFile(id, path)).text
        } catch {
          // If fetching disk fails, still offer reload/overwrite.
        }
        setNote({ kind: "conflict", words, version: error.version, disk })
      } else setNote({ kind: "problem", words })
    }
    setSaving(false)
  }
  const remove = async () => {
    if (deleting) return
    setDeleting(true)
    try {
      await send("DELETE", filePath(id, path), { version: draft?.version })
      drafts.delete(key)
      await props.onRemoved()
    } catch (error) {
      setNote({ kind: "problem", words: messageOf(error) })
      setDeleting(false)
    }
  }

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      <div className="flex h-10 shrink-0 items-center gap-2 border-b pr-3 pl-1.5">
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Files"
          title={`${props.tree ? "Hide" : "Show"} the files (${MAC ? "⌘B" : "Ctrl+B"})`}
          aria-expanded={props.tree}
          aria-controls="files"
          onClick={props.onTree}
        >
          <PanelLeftIcon />
        </Button>
        <span className="min-w-0 flex-1 truncate font-mono text-xs">
          <span className="text-muted-foreground">
            {path.slice(0, path.lastIndexOf("/") + 1)}
          </span>
          {path.slice(path.lastIndexOf("/") + 1)}
        </span>
        {note?.kind === "saved" && !changed && (
          <span role="status" className="fades text-xs text-ok">
            Saved
          </span>
        )}
        {drawn && (
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={seen ? "Show the code" : "Show the picture"}
            title={seen ? "Show the code" : "Show the picture"}
            onClick={() => setSeen(!seen)}
          >
            {seen ? <CodeIcon /> : <ImageIcon />}
          </Button>
        )}
        {!canEdit && (
          <span className="text-xs text-muted-foreground">Read only</span>
        )}
        {canEdit && draft && !seen && (
          <Button
            variant={comparing ? "secondary" : "ghost"}
            size="icon-sm"
            aria-label="Show what I changed"
            title="Show what I changed"
            aria-pressed={comparing}
            disabled={!changed && !comparing}
            onClick={() => setComparing(!comparing)}
          >
            <DiffIcon />
          </Button>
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
        {canEdit && text && (
          <Button
            size="sm"
            disabled={!changed || saving}
            onClick={() => void save()}
          >
            {saving ? "Saving…" : "Save"}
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
                disabled={deleting}
                onClick={() => void remove()}
              >
                {deleting ? "Deleting…" : "Delete"}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                disabled={deleting}
                onClick={() => setNote(null)}
              >
                Cancel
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
                Load disk version
              </Button>
              {note.version && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void save(note.version)}
                >
                  Keep mine (Overwrite)
                </Button>
              )}
            </>
          )}
        </div>
      )}
      {seen ? (
        <PictureView id={id} path={path} version={agent.version} />
      ) : draft ? (
        <Editor
          path={path}
          text={draft.text}
          line={props.line}
          readOnly={!canEdit}
          against={
            note?.kind === "conflict" && note.disk !== undefined
              ? note.disk
              : comparing
                ? draft.saved
                : null
          }
          marks={marks}
          spots={spots}
          known={known}
          onAsk={
            canEdit && dock.kindOf(agent).code !== false
              ? (from, to, text) => askAbout(id, path, from, to, text)
              : undefined
          }
          onChange={(text) => dock.edit(key, { text })}
          onSave={() => void save()}
        />
      ) : (
        !note && <Quiet>Loading…</Quiet>
      )}
    </div>
  )
}
