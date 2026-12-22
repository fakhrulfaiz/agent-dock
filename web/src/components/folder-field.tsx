import {
  CornerLeftUpIcon,
  FolderIcon,
  FolderOpenIcon,
  TriangleAlertIcon,
} from "lucide-react"
import { useEffect, useRef, useState } from "react"

import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { get, messageOf } from "@/lib/api"
import { inFolder } from "@/lib/new-agent"

type Place = {
  path: string
  parent: string | null
  roots: string[] // the drives of Windows
  folders: { name: string; path: string }[]
  more: boolean
  ours: boolean // of agent-dock itself, so it cannot be chosen
}

const lookAt = (path: string) =>
  get<Place>(`/folders?path=${encodeURIComponent(path)}`)

/** A folder of the computer agent-dock runs on: chosen from a list, or typed. Below it is always where that is. */
export function FolderField(props: {
  id: string
  value: string
  onChange: (path: string) => void
  required?: boolean
  disabled?: boolean
  base?: string // where a path that is not a full one starts
  empty: React.ReactNode // what happens without one
}) {
  const { value, base } = props
  const [choosing, setChoosing] = useState(false)
  const [seen, setSeen] = useState<{
    of: string
    place?: Place
    problem?: string
  }>()
  const typed = value.trim()
  const asked =
    typed && base && !/^([/\\~]|[a-z]:)/i.test(typed)
      ? inFolder(base, typed)
      : typed
  useEffect(() => {
    if (!asked) return
    let gone = false
    const timer = setTimeout(() => {
      lookAt(asked).then(
        (place) => !gone && setSeen({ of: asked, place }),
        (error) => !gone && setSeen({ of: asked, problem: messageOf(error) })
      )
    }, 250)
    return () => {
      gone = true
      clearTimeout(timer)
    }
  }, [asked])
  const now = asked && seen?.of === asked ? seen : undefined
  return (
    <>
      <div className="flex gap-2">
        <Input
          id={props.id}
          required={props.required}
          disabled={props.disabled}
          maxLength={1000}
          aria-describedby={`${props.id}-where`}
          className="min-w-0 flex-1 font-mono text-xs"
          value={value}
          onChange={(e) => props.onChange(e.target.value)}
        />
        <Button
          type="button"
          variant="outline"
          disabled={props.disabled}
          onClick={() => setChoosing(true)}
        >
          <FolderOpenIcon /> Choose…
        </Button>
      </div>
      <div
        id={`${props.id}-where`}
        role="status"
        className="min-h-4 text-xs wrap-anywhere text-muted-foreground"
      >
        {!typed && props.empty}
        {now?.place && (
          <>
            Folder: <Path>{now.place.path}</Path>
          </>
        )}
        {now?.problem && (
          <span className="flex items-start gap-1.5 text-warn">
            <TriangleAlertIcon className="mt-px size-3.5 shrink-0" />
            {now.problem}
          </span>
        )}
      </div>
      {choosing && (
        <Chooser
          from={now?.place?.path ?? ""}
          onClose={() => setChoosing(false)}
          onChoose={(path) => {
            props.onChange(path)
            setChoosing(false)
          }}
        />
      )}
    </>
  )
}

export const Path = (props: { children: React.ReactNode }) => (
  <span className="font-mono text-foreground">{props.children}</span>
)

function Chooser(props: {
  from: string
  onClose: () => void
  onChoose: (path: string) => void
}) {
  const [place, setPlace] = useState<Place>()
  const [problem, setProblem] = useState("")
  const list = useRef<HTMLDivElement>(null)
  const [at, setAt] = useState({ path: props.from })
  const open = (path: string) => setAt({ path })
  useEffect(() => {
    let gone = false
    lookAt(at.path).then(
      (found) => {
        if (gone) return
        setPlace(found)
        setProblem("")
        requestAnimationFrame(() => {
          list.current?.scrollTo(0, 0)
          list.current?.querySelector("button")?.focus()
        })
      },
      (error) => !gone && setProblem(messageOf(error))
    )
    return () => {
      gone = true
    }
  }, [at])

  const row =
    "flex min-h-9 w-full items-center gap-2 rounded-md px-2 text-left text-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
  return (
    <Dialog open onOpenChange={(on) => !on && props.onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Choose a folder</DialogTitle>
          <DialogDescription className="wrap-anywhere" aria-live="polite">
            {place ? (
              <>
                You are in <Path>{place.path}</Path>
              </>
            ) : (
              "Loading…"
            )}
          </DialogDescription>
        </DialogHeader>
        {place && place.roots.length > 1 && (
          <div className="flex flex-wrap gap-2">
            {place.roots.map((root) => (
              <Button
                key={root}
                type="button"
                variant="outline"
                size="sm"
                onClick={() => open(root)}
              >
                {root}
              </Button>
            ))}
          </div>
        )}
        <div
          ref={list}
          className="h-72 overflow-y-auto rounded-lg border p-1"
          aria-label="Folders"
          role="group"
        >
          {place?.parent && (
            <button
              type="button"
              className={row}
              onClick={() => open(place.parent!)}
            >
              <CornerLeftUpIcon className="size-4 shrink-0 text-muted-foreground" />
              Up one folder
            </button>
          )}
          {place?.folders.map((one) => (
            <button
              key={one.path}
              type="button"
              className={row}
              onClick={() => open(one.path)}
            >
              <FolderIcon className="size-4 shrink-0 text-muted-foreground" />
              <span className="min-w-0 truncate">{one.name}</span>
            </button>
          ))}
          {place && !place.folders.length && (
            <p className="p-2 text-sm text-muted-foreground">
              No folders in here.
            </p>
          )}
          {place?.more && (
            <p className="p-2 text-sm text-muted-foreground">
              There are more. Type the path of one that is not shown.
            </p>
          )}
        </div>
        <Problem>{problem}</Problem>
        {place?.ours && (
          <p className="text-sm text-muted-foreground">
            agent-dock keeps its own files here, so open another folder to
            choose it.
          </p>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" onClick={props.onClose}>
            Cancel
          </Button>
          <Button
            type="button"
            disabled={!place || place.ours}
            onClick={() => props.onChoose(place!.path)}
          >
            Choose this folder
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
