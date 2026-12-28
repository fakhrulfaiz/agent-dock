import {
  BanIcon,
  ClockIcon,
  DownloadIcon,
  KeyRoundIcon,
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
  starting: LoaderCircleIcon,
  queued: ClockIcon,
  needs_key: KeyRoundIcon,
  ready: CheckIcon,
  new: DownloadIcon,
  answered: CheckIcon,
  waiting: CircleHelpIcon,
  input_required: CircleHelpIcon,
  done: CheckIcon,
  completed: CheckIcon,
  passed: CheckIcon,
  failed: XIcon,
  refused: BanIcon,
  stopped: SquareIcon,
  cancelled: SquareIcon,
}
const COLORS: Record<string, string> = {
  running: "text-primary",
  stopping: "text-primary",
  starting: "text-primary",
  waiting: "text-warn",
  input_required: "text-warn",
  needs_key: "text-warn",
  new: "text-warn",
  done: "text-ok",
  completed: "text-ok",
  passed: "text-ok",
  ready: "text-ok",
  failed: "text-destructive",
}

export function StateIcon(props: { state: string; pops?: boolean }) {
  const { state } = props
  const Icon = ICONS[state]
  if (!Icon) return null
  return (
    <Icon
      aria-hidden
      className={cn(
        "size-3.5 shrink-0",
        props.pops && state !== "running" && "pops",
        COLORS[state],
        Icon === LoaderCircleIcon && "animate-spin motion-reduce:animate-none"
      )}
    />
  )
}

/** `pill`: on a ground of its own colour, where it is the main thing to see. */
export function State({ state, pill }: { state: string; pill?: boolean }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 align-middle text-xs whitespace-nowrap",
        pill &&
          "h-5.5 rounded-full bg-[color-mix(in_oklab,currentColor_13%,transparent)] px-2 font-medium",
        COLORS[state] ?? "text-muted-foreground"
      )}
    >
      <StateIcon state={state} />
      {STATES[state] ?? state}
    </span>
  )
}
