import { ChevronsUpDownIcon } from "lucide-react"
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
import type { Model } from "@/lib/types"

export function ModelPicker(props: {
  models: Model[]
  value: string
  onChange: (id: string) => void
  empty?: string // what no choice means; with it, no choice can be chosen again
  disabled?: boolean
  variant?: "ghost" | "outline"
}) {
  const [open, setOpen] = useState(false)
  const name =
    props.models.find((m) => m.id === props.value)?.name ??
    (props.value || props.empty || "")
  const models = props.empty
    ? [{ id: "", name: props.empty }, ...props.models]
    : props.models
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          <Button
            variant={props.variant ?? "ghost"}
            disabled={props.disabled}
            size="sm"
            className={
              props.variant === "outline"
                ? "h-8 w-full min-w-0 justify-between font-normal"
                : "min-w-0 shrink text-muted-foreground"
            }
            aria-label={`Model: ${name || "none"}`}
          />
        }
      >
        <span className="truncate">{name || "Model"}</span>
        <ChevronsUpDownIcon />
      </PopoverTrigger>
      <PopoverContent align="start" side="top" className="w-80 p-0">
        <Command>
          <CommandInput placeholder="Search models" />
          <CommandList>
            <CommandEmpty>No match</CommandEmpty>
            <CommandGroup>
              {models.map((m) => (
                <CommandItem
                  key={m.id}
                  value={m.id || "none"}
                  keywords={[m.name]}
                  data-checked={m.id === props.value}
                  onSelect={() => {
                    props.onChange(m.id)
                    setOpen(false)
                  }}
                >
                  <span className="grid min-w-0">
                    <span className="truncate">{m.name}</span>
                    {m.id && m.name !== m.id && (
                      <span className="truncate text-xs text-muted-foreground">
                        {m.id}
                      </span>
                    )}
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
