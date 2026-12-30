// What can be typed after a slash or an @ in a message box: a list over the box, while the cursor stays in the text.
import { useEffect, useRef, useState } from "react"
import type { KeyboardEvent, RefObject } from "react"

import type { Command } from "@/lib/types"
import { cn } from "@/lib/utils"

/** `words`: what goes into the message. */
export type Mention = { name: string; about: string; words: string }
type Item = { key: string; shown: string; about: string; words: string }

const MOST = 50 // that show at once; typing narrows them down

/** Those that begin with it first, then those that have it in the name, then in the description. */
function matching(items: Item[], typed: string) {
  const want = typed.toLowerCase()
  const rank = (item: Item) => {
    const name = item.shown.slice(1).toLowerCase()
    if (name.startsWith(want)) return 0
    // "chat" finds web/chat.py, and "review" finds plugin:review.
    if (name.split(/[/:\\]/).some((part) => part.startsWith(want))) return 1
    if (name.includes(want)) return 2
    return item.about.toLowerCase().includes(want) ? 3 : 4
  }
  return items
    .map((item) => ({ item, rank: rank(item) }))
    .filter((one) => one.rank < 4)
    .sort((a, b) => a.rank - b.rank)
    .map((one) => one.item)
}

export function useTypingMenu(props: {
  box: RefObject<HTMLTextAreaElement | null>
  draft: string
  write: (text: string) => void
  commands: Command[] | null // null: not known yet
  mentions?: Mention[] | null
  /** Called when a person begins to mention something. */
  onMention?: () => void
  more?: React.ReactNode // under the commands
}) {
  const { box, draft, write, commands, mentions } = props
  const [at, setAt] = useState(0) // where the cursor is
  const [closed, setClosed] = useState("") // the text for which it was closed
  const [chosen, setChosen] = useState(0)
  const before = draft.slice(0, at)
  const slash = /^\/(\S*)$/.exec(before)
  const mention = mentions === undefined ? null : /(?:^|\s)@(\S*)$/.exec(before)
  const typed = (slash ?? mention)?.[1] ?? ""
  const all: Item[] | null = slash
    ? (commands?.map((c) => ({
        key: c.name,
        shown: `/${c.name}`,
        about: c.about || c.hint,
        words: `/${c.name} `,
      })) ?? null)
    : (mentions?.map((m) => ({
        key: m.words,
        shown: `@${m.name}`,
        about: m.about,
        words: `${m.words} `,
      })) ?? null)
  const found = matching(all ?? [], typed)
  const items = found.slice(0, MOST)
  // A path or a word with an @ that is none of these is only text.
  const open =
    Boolean(slash || mention) &&
    closed !== before &&
    (items.length > 0 || !all || (slash !== null && !typed))
  const now = Math.min(chosen, Math.max(0, items.length - 1))
  const list = useRef<HTMLUListElement>(null)

  const mentioning = Boolean(mention)
  const { onMention } = props
  const asked = useRef(onMention)
  useEffect(() => {
    asked.current = onMention
  })
  useEffect(() => {
    if (mentioning) asked.current?.()
  }, [mentioning])
  useEffect(() => {
    list.current
      ?.querySelector('[aria-selected="true"]')
      ?.scrollIntoView({ block: "nearest" })
  }, [now, open])

  const put = (text: string, cursor: number) => {
    write(text)
    setAt(cursor)
    setChosen(0)
    requestAnimationFrame(() => {
      box.current?.focus()
      box.current?.setSelectionRange(cursor, cursor)
    })
  }
  const choose = (item: Item) => {
    const start = at - typed.length - 1
    const rest = draft.slice(at).replace(/^ /, "")
    put(draft.slice(0, start) + item.words + rest, start + item.words.length)
  }
  return {
    open,
    /** Begins a command or a mention, for a button. */
    begin(sign: "/" | "@") {
      setClosed("")
      if (sign === "/") return put(draft.startsWith("/") ? draft : "/", 1)
      const text = draft && !/\s$/.test(draft) ? `${draft} @` : `${draft}@`
      put(text, text.length)
    },
    onSelect() {
      const cursor = box.current?.selectionStart ?? 0
      if (cursor === at) return
      setAt(cursor)
      setChosen(0)
    },
    /** Whether the key was for the list. */
    onKeyDown(e: KeyboardEvent): boolean {
      if (!open || e.nativeEvent.isComposing) return false
      if (e.key === "Escape") setClosed(before)
      else if (!items.length) return false
      else if (e.key === "ArrowDown") setChosen((now + 1) % items.length)
      else if (e.key === "ArrowUp")
        setChosen((now + items.length - 1) % items.length)
      else if ((e.key === "Tab" || e.key === "Enter") && !e.shiftKey) {
        // A command that is there in full goes.
        if (e.key === "Enter" && items[now].shown.slice(1) === typed)
          return false
        choose(items[now])
      } else return false
      e.preventDefault()
      e.stopPropagation()
      return true
    },
    menu: open && (
      <div className="from-below overflow-hidden rounded-lg bg-popover text-sm text-popover-foreground shadow-pop ring-1 ring-border">
        {!all ? (
          <p role="status" className="p-3 text-muted-foreground">
            Loading…
          </p>
        ) : !items.length ? (
          <p className="p-3 text-muted-foreground">No commands</p>
        ) : (
          <ul
            ref={list}
            role="listbox"
            aria-label={slash ? "Commands" : "Files and nodes"}
            className="max-h-64 overflow-y-auto p-1"
          >
            {items.map((item, i) => (
              <li
                key={item.key}
                role="option"
                aria-selected={i === now}
                title={item.about || undefined}
                className={cn(
                  "flex cursor-pointer items-baseline gap-2 rounded-sm px-2 py-1.5",
                  i === now && "bg-muted"
                )}
                onPointerMove={() => setChosen(i)}
                onPointerDown={(e) => {
                  e.preventDefault() // the cursor stays in the text
                  choose(item)
                }}
              >
                <span className="max-w-[60%] shrink-0 truncate font-mono text-xs">
                  {item.shown}
                </span>
                <span className="min-w-0 truncate text-xs text-muted-foreground">
                  {item.about}
                </span>
              </li>
            ))}
            {found.length > items.length && (
              <li
                role="presentation"
                className="px-2 py-1.5 text-xs text-muted-foreground"
              >
                {found.length - items.length} more. Type to find them
              </li>
            )}
          </ul>
        )}
        {slash && props.more}
      </div>
    ),
  }
}
