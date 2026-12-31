import { ChevronRightIcon } from "lucide-react"
import { useId, useState } from "react"

import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { cn } from "@/lib/utils"

/** A label over its control. Use `group` for composite or read-only controls without a single input `id`. */
export function Field(props: {
  label: string
  note?: React.ReactNode
  error?: React.ReactNode
  group?: boolean
  className?: string
  children: (id: string, describedBy?: string) => React.ReactNode
}) {
  const id = useId()
  const hintId = props.error || props.note ? `${id}-hint` : undefined
  if (props.group) {
    return (
      <fieldset
        aria-describedby={hintId}
        className={cn("grid min-w-0 content-start gap-1.5", props.className)}
      >
        <legend className="mb-1 text-xs font-medium text-muted-foreground">
          {props.label}
        </legend>
        {props.children(id, hintId)}
        {props.error ? (
          <p id={hintId} role="alert" className="text-xs text-destructive">
            {props.error}
          </p>
        ) : (
          props.note && (
            <p id={hintId} className="text-xs text-muted-foreground">
              {props.note}
            </p>
          )
        )}
      </fieldset>
    )
  }
  return (
    <div className={cn("grid min-w-0 content-start gap-1.5", props.className)}>
      <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
        {props.label}
      </label>
      {props.children(id, hintId)}
      {props.error ? (
        <p id={hintId} role="alert" className="text-xs text-destructive">
          {props.error}
        </p>
      ) : (
        props.note && (
          <p id={hintId} className="text-xs text-muted-foreground">
            {props.note}
          </p>
        )
      )}
    </div>
  )
}

/** Shared inline destructive confirmation: destructive button left, Cancel right. */
export function ConfirmInline(props: {
  label?: string
  verb?: string
  busy?: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 text-sm">
      {props.label && <span className="text-foreground">{props.label}</span>}
      <Button
        type="button"
        variant="destructive"
        size="sm"
        disabled={props.busy}
        onClick={props.onConfirm}
      >
        {props.verb ?? "Remove"}
      </Button>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={props.busy}
        onClick={props.onCancel}
      >
        Cancel
      </Button>
    </span>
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
        className="size-4.5 shrink-0 accent-primary"
        checked={props.checked}
        required={props.required}
        disabled={props.disabled}
        onChange={(e) => props.onChange(e.target.checked)}
      />
      {props.children}
    </label>
  )
}

/** A part of a page, on its own ground. One that `folds` is shut until it is pressed. */
export function Card(props: {
  title: string
  note?: string
  folds?: boolean
  className?: string
  children: React.ReactNode
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const body = cn("grid gap-4", props.className, props.folds && "pt-4 pb-6")
  if (props.folds)
    return (
      <Collapsible
        open={open}
        onOpenChange={setOpen}
        className="border-t first:border-t-0"
      >
        <h3>
          <CollapsibleTrigger className="flex w-full items-center gap-2 pt-4 pb-1 text-left text-sm font-semibold outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset">
            <ChevronRightIcon
              aria-hidden
              className={cn("size-4 transition-transform", open && "rotate-90")}
            />
            {props.title}
          </CollapsibleTrigger>
        </h3>
        <CollapsibleContent className={body}>
          {props.children}
        </CollapsibleContent>
      </Collapsible>
    )
  return (
    <section
      aria-labelledby={id}
      className="border-t py-5 first:border-t-0 first:pt-0"
    >
      <header className="mb-4">
        <h3 id={id} className="text-sm font-semibold">
          {props.title}
        </h3>
        {props.note && (
          <p className="text-xs text-muted-foreground">{props.note}</p>
        )}
      </header>
      <div className={body}>{props.children}</div>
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
