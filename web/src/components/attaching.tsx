// Adding files to a message: with the paper clip, by dropping them, or by pasting.
import { useRef, useState, type RefObject } from "react"

import { wrongWith } from "@/lib/attachments"
import type { Chat } from "@/lib/chat"
import { dock } from "@/lib/dock"
import type { Agent } from "@/lib/types"

/** `takes`: whether files can be added now. `box`: where the person types. */
export function useAttaching(props: {
  chat: Chat
  to: Pick<Agent, "name" | "files">
  takes: boolean
  box: RefObject<HTMLTextAreaElement | null>
}) {
  const { chat, to, takes } = props
  const picker = useRef<HTMLInputElement>(null)
  const [wrong, setWrong] = useState("")
  const [over, setOver] = useState(false)
  const attach = (more: File[]) => {
    if (!more.length) return
    const files = [...chat.files, ...more]
    const problem = wrongWith(to, files, dock.fileBytes)
    setWrong(problem)
    if (!problem) chat.attach(files)
    props.box.current?.focus()
  }
  return {
    wrong,
    over,
    forget: () => setWrong(""),
    choose: () => picker.current?.click(),
    remove: (at: number) => {
      setWrong("")
      chat.attach(chat.files.toSpliced(at, 1))
    },
    picker: (
      <input
        ref={picker}
        type="file"
        multiple
        hidden
        accept={
          to.files && !to.files.any && !to.files.text
            ? to.files.types.join(",")
            : undefined
        }
        onChange={(e) => {
          attach([...(e.target.files ?? [])])
          e.target.value = "" // so that the same one can be chosen again
        }}
      />
    ),
    /** For the element that files are dropped on. */
    target: {
      onDragOver: (e: React.DragEvent) => {
        if (!takes || !e.dataTransfer.types.includes("Files")) return
        e.preventDefault()
        setOver(true)
      },
      onDragLeave: () => setOver(false),
      onDrop: (e: React.DragEvent) => {
        setOver(false)
        if (!takes || !e.dataTransfer.files.length) return
        e.preventDefault()
        attach([...e.dataTransfer.files])
      },
      onPaste: (e: React.ClipboardEvent) => {
        if (!takes || !e.clipboardData.files.length) return
        e.preventDefault()
        attach([...e.clipboardData.files])
      },
    },
  }
}
