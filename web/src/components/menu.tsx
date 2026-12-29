// A short list of things to do, behind one button.
import type { LucideIcon } from "lucide-react"
import { useState } from "react"

import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { cn } from "@/lib/utils"

export type MenuItem = {
  id: string
  label: string
  note?: string
  icon?: LucideIcon
  isOn?: boolean // for one that is switched
  onPick: () => void
}

export function Menu(props: {
  button: React.ReactElement
  /** Of the button. */
  children: React.ReactNode
  items: MenuItem[]
  /** Above the things to do. */
  about?: React.ReactNode
  className?: string
}) {
  const [open, setOpen] = useState(false)
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={props.button}>{props.children}</PopoverTrigger>
      <PopoverContent
        align="end"
        className={cn("w-60 gap-0 p-1", props.className)}
      >
        {props.about && (
          <div className="mb-1 grid gap-0.5 border-b px-2.5 pt-1.5 pb-2.5 text-xs text-muted-foreground">
            {props.about}
          </div>
        )}
        {props.items.map(({ icon: Icon, ...one }) => (
          <button
            key={one.id}
            type="button"
            aria-pressed={one.isOn}
            className="flex min-h-8 w-full items-start gap-2.5 rounded-md px-2.5 py-1.5 text-left text-sm transition-colors outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
            onClick={() => {
              setOpen(false)
              one.onPick()
            }}
          >
            {Icon && (
              <Icon
                aria-hidden
                className="mt-0.5 size-4 shrink-0 text-muted-foreground"
              />
            )}
            <span className="min-w-0">
              {one.label}
              {one.note && (
                <span className="block text-xs text-muted-foreground">
                  {one.note}
                </span>
              )}
            </span>
          </button>
        ))}
      </PopoverContent>
    </Popover>
  )
}
