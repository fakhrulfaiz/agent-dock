import {
  BracesIcon,
  ChevronRightIcon,
  FileCodeIcon,
  FileCogIcon,
  FileTextIcon,
  FolderIcon,
  FolderOpenIcon,
  PlusIcon,
} from "lucide-react"
import { useState } from "react"

import { linkTo } from "@/lib/route"
import { cn } from "@/lib/utils"

type Folder = { path: string; folders: Map<string, Folder>; files: string[] }

function treeOf(paths: string[]) {
  const root: Folder = { path: "", folders: new Map(), files: [] }
  for (const path of paths) {
    const names = path.split("/").slice(0, -1)
    let at = root
    for (const name of names) {
      const inside = at.path ? `${at.path}/${name}` : name
      if (!at.folders.has(name))
        at.folders.set(name, { path: inside, folders: new Map(), files: [] })
      at = at.folders.get(name)!
    }
    at.files.push(path)
  }
  return root
}

const ICONS: Record<string, [typeof FileTextIcon, string]> = {
  py: [FileCodeIcon, "text-primary"],
  js: [FileCodeIcon, "text-primary"],
  ts: [FileCodeIcon, "text-primary"],
  json: [BracesIcon, "text-warn"],
  yaml: [FileCogIcon, "text-ok"],
  yml: [FileCogIcon, "text-ok"],
  toml: [FileCogIcon, "text-ok"],
}

const Dot = () => (
  <span className="ml-auto text-warn" title="Not saved">
    ●<span className="sr-only"> not saved</span>
  </span>
)

type Shown = {
  agent: string
  open: string
  unsaved: (path: string) => boolean
  onNew?: (folder: string) => void
}

/** The files in their folders. Folders start open; the one with the open file cannot hide it. */
export function FileTree(props: Shown & { files: string[] }) {
  const { files, ...shown } = props
  return (
    <ul aria-label="Files">
      <Inside folder={treeOf(files)} depth={0} {...shown} />
    </ul>
  )
}

const indent = (depth: number) => ({ paddingLeft: 6 + depth * 14 })

function Inside(props: Shown & { folder: Folder; depth: number }) {
  const { folder, depth, ...shown } = props
  const sorted = [...folder.folders].sort(([a], [b]) => a.localeCompare(b))
  return (
    <>
      {sorted.map(([name, inner]) => (
        <Branch
          key={name}
          name={name}
          folder={inner}
          depth={depth}
          {...shown}
        />
      ))}
      {folder.files.map((path) => {
        const name = path.split("/").at(-1)!
        const [Icon, color] = ICONS[name.split(".").at(-1)!] ?? [
          FileTextIcon,
          "text-muted-foreground",
        ]
        return (
          <li key={path}>
            <a
              href={linkTo(shown.agent, "code", path)}
              aria-current={path === shown.open ? "true" : undefined}
              title={path}
              style={indent(depth)}
              className={cn(
                "flex min-h-7 items-center gap-1.5 rounded-md pr-2 text-[13px] hover:bg-muted",
                path === shown.open && "bg-accent font-medium hover:bg-accent"
              )}
            >
              <span className="w-3.5 shrink-0" />
              <Icon aria-hidden className={cn("size-4 shrink-0", color)} />
              <span className="truncate">{name}</span>
              {shown.unsaved(path) && <Dot />}
            </a>
          </li>
        )
      })}
    </>
  )
}

function Branch(
  props: Shown & { name: string; folder: Folder; depth: number }
) {
  const { name, folder, depth, ...shown } = props
  const [shut, setShut] = useState(false)
  const holds = shown.open.startsWith(`${folder.path}/`)
  const Icon = shut ? FolderIcon : FolderOpenIcon
  return (
    <li>
      <div className="group/folder flex items-center rounded-md hover:bg-muted">
        <button
          type="button"
          aria-expanded={!shut}
          style={indent(depth)}
          className="flex min-h-7 min-w-0 flex-1 items-center gap-1.5 text-left text-[13px]"
          onClick={() => setShut(!shut)}
        >
          <ChevronRightIcon
            aria-hidden
            className={cn(
              "size-3.5 shrink-0 text-muted-foreground transition-transform duration-150 motion-reduce:transition-none",
              !shut && "rotate-90"
            )}
          />
          <Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
          <span className={cn("truncate", shut && holds && "font-medium")}>
            {name}
          </span>
        </button>
        {shown.onNew && (
          <button
            type="button"
            aria-label={`New file in ${folder.path}`}
            title="New file in this folder"
            className="grid size-6 shrink-0 place-items-center rounded-md text-muted-foreground opacity-0 group-hover/folder:opacity-100 hover:text-foreground focus-visible:opacity-100"
            onClick={() => {
              setShut(false)
              shown.onNew!(`${folder.path}/`)
            }}
          >
            <PlusIcon aria-hidden className="size-3.5" />
          </button>
        )}
      </div>
      {!shut && (
        <ul>
          <Inside folder={folder} depth={depth + 1} {...shown} />
        </ul>
      )}
    </li>
  )
}
