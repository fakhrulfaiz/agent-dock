import {
  BanIcon,
  CheckIcon,
  CircleHelpIcon,
  LoaderCircleIcon,
  SquareIcon,
  XIcon,
} from "lucide-react"

import { STATES } from "@/lib/format"
import { cn } from "@/lib/utils"

const ICONS: Record<string, typeof CheckIcon> = {
  running: LoaderCircleIcon,
  stopping: LoaderCircleIcon,
  queued: LoaderCircleIcon,
  waiting: CircleHelpIcon,
  input_required: CircleHelpIcon,
  done: CheckIcon,
  completed: CheckIcon,
  failed: XIcon,
  refused: BanIcon,
  stopped: SquareIcon,
  cancelled: SquareIcon,
}
const COLORS: Record<string, string> = {
  running: "text-primary",
  stopping: "text-primary",
  waiting: "text-warn",
  input_required: "text-warn",
  needs_key: "text-warn",
  done: "text-ok",
  completed: "text-ok",
  ready: "text-ok",
  failed: "text-destructive",
}

export function StateIcon({ state }: { state: string }) {
  const Icon = ICONS[state]
  if (!Icon) return null
  return (
    <Icon
      aria-hidden
      className={cn(
        "size-3.5 shrink-0",
        COLORS[state],
        Icon === LoaderCircleIcon && "animate-spin motion-reduce:animate-none"
      )}
    />
  )
}

export function State({ state }: { state: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 text-xs whitespace-nowrap",
        COLORS[state] ?? "text-muted-foreground"
      )}
    >
      <StateIcon state={state} />
      {STATES[state] ?? state}
    </span>
  )
}
