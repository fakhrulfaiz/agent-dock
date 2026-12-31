// A short list of things to do, behind one button.
import { Menu as BaseMenu } from "@base-ui/react/menu"
import { CheckIcon, type LucideIcon } from "lucide-react"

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
  return (
    <BaseMenu.Root>
      <BaseMenu.Trigger render={props.button}>{props.children}</BaseMenu.Trigger>
      <BaseMenu.Portal>
        <BaseMenu.Positioner align="end" sideOffset={4} className="z-50">
          <BaseMenu.Popup
            className={cn(
              "z-50 grid w-60 gap-0 rounded-lg bg-popover p-1 text-popover-foreground shadow-pop ring-1 ring-border outline-none",
              props.className
            )}
          >
            {props.about && (
              <div className="mb-1 grid gap-0.5 border-b px-2.5 pt-1.5 pb-2.5 text-xs text-muted-foreground">
                {props.about}
              </div>
            )}
            {props.items.map(({ icon: Icon, ...one }) => (
              <BaseMenu.Item
                key={one.id}
                onClick={() => one.onPick()}
                className="flex min-h-8 w-full cursor-pointer items-start gap-2.5 rounded-md px-2.5 py-1.5 text-left text-sm transition-colors outline-none data-highlighted:bg-muted"
              >
                {Icon && (
                  <Icon
                    aria-hidden
                    className="mt-0.5 size-4 shrink-0 text-muted-foreground"
                  />
                )}
                <span className="min-w-0 flex-1">
                  {one.label}
                  {one.note && (
                    <span className="block text-xs text-muted-foreground">
                      {one.note}
                    </span>
                  )}
                </span>
                {one.isOn && (
                  <CheckIcon
                    aria-hidden
                    className="mt-0.5 size-4 shrink-0 text-primary"
                  />
                )}
              </BaseMenu.Item>
            ))}
          </BaseMenu.Popup>
        </BaseMenu.Positioner>
      </BaseMenu.Portal>
    </BaseMenu.Root>
  )
}
