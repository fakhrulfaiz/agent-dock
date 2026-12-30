import { HistoryIcon } from "lucide-react"
import { useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { get, messageOf, of } from "@/lib/api"
import type { Chat } from "@/lib/chat"

type Earlier = { id: string; message: string; messages: number; latest: number }

const when = (seconds: number) =>
  new Date(seconds * 1000).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  })

/** The conversations with the coding agent about this agent, to go on with one. */
export function EarlierChats(props: {
  agent: string
  chat: Chat
  disabled: boolean
}) {
  const { agent, chat } = props
  const [open, setOpen] = useState(false)
  const [list, setList] = useState<Earlier[] | null>(null)
  const [problem, setProblem] = useState("")
  return (
    <Popover
      open={open}
      onOpenChange={(now) => {
        setOpen(now)
        if (!now) return
        setProblem("")
        get<{ conversations: Earlier[] }>(of(agent, "/ask/conversations")).then(
          (found) => setList(found.conversations),
          (error) => setProblem(messageOf(error))
        )
      }}
    >
      <PopoverTrigger
        render={
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Earlier conversations"
            title="Earlier conversations"
            disabled={props.disabled}
          />
        }
      >
        <HistoryIcon />
      </PopoverTrigger>
      <PopoverContent
        align="end"
        className="w-88 max-w-[calc(100vw-2rem)] p-0"
        // Escape closes only this, not the panel around it.
        onKeyDown={(e) => {
          if (e.key !== "Escape") return
          e.stopPropagation()
          setOpen(false)
        }}
      >
        <Command>
          <CommandInput placeholder="Search conversations" />
          <CommandList>
            <CommandEmpty>
              {problem || (list ? "No conversation" : "Loading…")}
            </CommandEmpty>
            <CommandGroup>
              {list?.map((one) => (
                <CommandItem
                  key={one.id}
                  value={one.id}
                  keywords={[one.message]}
                  data-checked={one.id === chat.context}
                  onSelect={() => {
                    setOpen(false)
                    if (one.id !== chat.context) void chat.resume(one.id)
                  }}
                >
                  <span className="grid min-w-0">
                    <span className="truncate">{one.message}</span>
                    <span className="truncate text-xs text-muted-foreground">
                      {when(one.latest)} · {one.messages}{" "}
                      {one.messages === 1 ? "message" : "messages"}
                    </span>
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
