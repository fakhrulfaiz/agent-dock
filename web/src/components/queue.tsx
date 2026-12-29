import { CornerDownRightIcon, PencilIcon, SendIcon, XIcon } from "lucide-react"
import type { RefObject } from "react"

import { Button } from "@/components/ui/button"
import type { Chat } from "@/lib/chat"

/** Messages that go when the agent is done, in their order. */
export function Queue(props: {
  chat: Chat
  box: RefObject<HTMLTextAreaElement | null>
}) {
  const { chat, box } = props
  if (!chat.queue.length) return null
  // A message now would be the answer to its question.
  const asks = !chat.busy && chat.last?.state === "input_required"
  return (
    <ul
      aria-label="Messages that wait"
      className="mb-2 grid max-h-[30svh] gap-1 overflow-y-auto"
    >
      {chat.queue.map((item) => {
        const words = item.said || item.files.map((f) => f.name).join(", ")
        return (
          <li
            key={item.id}
            className="from-below flex min-w-0 items-center gap-1 rounded-lg bg-well py-1 pr-1 pl-2.5 text-sm"
          >
            <CornerDownRightIcon className="size-3.5 shrink-0 text-muted-foreground" />
            <span className="min-w-0 flex-1 truncate px-1" title={words}>
              {words}
            </span>
            {item.said && item.files.length > 0 && (
              <span className="shrink-0 text-xs text-muted-foreground">
                {item.files.length === 1
                  ? "1 file"
                  : `${item.files.length} files`}
              </span>
            )}
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Send now"
              title="Send now. Stops what it does"
              disabled={asks || chat.stopping}
              onClick={() => void chat.sendNow(item.id)}
            >
              <SendIcon />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Edit"
              title="Edit"
              onClick={() => {
                chat.takeBack(item.id)
                box.current?.focus()
              }}
            >
              <PencilIcon />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Remove"
              title="Remove"
              onClick={() => chat.unqueue(item.id)}
            >
              <XIcon />
            </Button>
          </li>
        )
      })}
    </ul>
  )
}
