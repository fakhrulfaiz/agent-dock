import { BrandIcon } from "@/components/brand-icon"
import { cn } from "@/lib/utils"

/** The logo of what an agent is made with, on its own ground. `live`: it works right now. */
export function AgentTile(props: {
  icon: string
  live?: boolean
  className?: string
}) {
  return (
    <span
      aria-hidden
      className={cn(
        "relative grid size-8 shrink-0 place-items-center rounded-[9px] border bg-tile text-foreground [&>svg]:size-5",
        props.live && "lives border-primary",
        props.className
      )}
    >
      <BrandIcon name={props.icon} />
    </span>
  )
}
