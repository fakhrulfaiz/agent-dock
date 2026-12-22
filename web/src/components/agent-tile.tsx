import { cn } from "@/lib/utils"

const HUES = 6

/** The first letter of an agent, in a colour that is always the same for it. */
export function AgentTile(props: {
  id: string
  name: string
  className?: string
}) {
  let sum = 0
  for (const c of props.id) sum = (sum * 31 + c.charCodeAt(0)) % 9973
  return (
    <span
      aria-hidden
      className={cn(
        "grid size-8 shrink-0 place-items-center rounded-lg text-sm font-semibold uppercase",
        `hue-${sum % HUES}`,
        props.className
      )}
    >
      {[...props.name.trim()][0] ?? "?"}
    </span>
  )
}
