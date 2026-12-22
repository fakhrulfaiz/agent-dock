import { useId } from "react"

import { cn } from "@/lib/utils"

/** A label over its control. The control gets the id to belong to it. */
export function Field(props: {
  label: string
  note?: React.ReactNode
  className?: string
  children: (id: string) => React.ReactNode
}) {
  const id = useId()
  return (
    <div className={cn("grid min-w-0 content-start gap-1.5", props.className)}>
      <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
        {props.label}
      </label>
      {props.children(id)}
      {props.note && (
        <p className="text-xs text-muted-foreground">{props.note}</p>
      )}
    </div>
  )
}

export function Check(props: {
  checked: boolean
  onChange: (checked: boolean) => void
  required?: boolean
  disabled?: boolean
  children: React.ReactNode
}) {
  return (
    <label className="flex min-h-6 items-center gap-2 text-sm">
      <input
        type="checkbox"
        className="size-4.5 accent-primary"
        checked={props.checked}
        required={props.required}
        disabled={props.disabled}
        onChange={(e) => props.onChange(e.target.checked)}
      />
      {props.children}
    </label>
  )
}

/** A part of a page, on its own ground. */
export function Card(props: {
  title: string
  note?: string
  className?: string
  children: React.ReactNode
}) {
  const id = useId()
  return (
    <section
      aria-labelledby={id}
      className="overflow-hidden rounded-xl border bg-board"
    >
      <header className="border-b px-4 py-3">
        <h3 id={id} className="text-sm font-semibold">
          {props.title}
        </h3>
        {props.note && (
          <p className="text-xs text-muted-foreground">{props.note}</p>
        )}
      </header>
      <div className={cn("grid gap-4 p-4", props.className)}>
        {props.children}
      </div>
    </section>
  )
}

export const Problem = ({ children }: { children: React.ReactNode }) =>
  children ? (
    <p role="alert" className="text-sm text-destructive">
      {children}
    </p>
  ) : null

export const Quiet = ({ children }: { children: React.ReactNode }) => (
  <p className="p-4 text-sm text-muted-foreground">{children}</p>
)
