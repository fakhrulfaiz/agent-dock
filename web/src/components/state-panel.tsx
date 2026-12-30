// What the nodes of a graph share: each field, and which nodes read and write it.
import { PencilIcon, PlusIcon, Trash2Icon, XIcon } from "lucide-react"
import { useEffect, useRef } from "react"

import { Button } from "@/components/ui/button"
import type { Offers, SharedField } from "@/lib/edits"

function Users(props: {
  label: string
  nodes: string[]
  nameOf: (node: string) => string
  onPick: (node: string) => void
}) {
  if (!props.nodes.length) return null
  return (
    <div className="flex flex-wrap items-baseline gap-x-2">
      <dt className="text-muted-foreground">{props.label}</dt>
      {props.nodes.map((node) => (
        <dd key={node}>
          <button
            type="button"
            className="min-h-6 text-primary hover:underline"
            onClick={() => props.onPick(node)}
          >
            {props.nameOf(node)}
          </button>
        </dd>
      ))}
    </div>
  )
}

export function StatePanel(props: {
  offers: Offers & { state: NonNullable<Offers["state"]> }
  nameOf: (node: string) => string
  onAction: (at: string, action: string) => void
  onPick: (node: string) => void
  onClose: () => void
}) {
  const { offers, onAction, onPick } = props
  const { fields, unclear } = offers.state
  const panel = useRef<HTMLElement>(null)
  useEffect(() => panel.current?.focus({ preventScroll: true }), [])
  const unused = (f: SharedField) =>
    !f.reads.length && !f.writes.length && !unclear.length
  return (
    <aside
      ref={panel}
      tabIndex={-1}
      aria-label="State"
      className="from-right flex w-[min(24rem,42%)] shrink-0 flex-col border-l bg-card outline-none max-[860px]:absolute max-[860px]:inset-0 max-[860px]:z-10 max-[860px]:w-full"
    >
      <header className="flex items-start gap-2 border-b p-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold">State</h3>
          <p className="text-xs text-muted-foreground">Shared by all nodes</p>
        </div>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Close state"
          onClick={props.onClose}
        >
          <XIcon />
        </Button>
      </header>
      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] content-start gap-3 overflow-y-auto p-3">
        <ul className="grid divide-y rounded-lg bg-well">
          {fields.map((f) => (
            <li key={f.at} className="flex items-start gap-1 py-2 pr-1.5 pl-3">
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-mono text-sm font-semibold wrap-anywhere">
                    {f.name}
                  </span>
                  <span className="text-xs wrap-anywhere text-muted-foreground">
                    {f.type}
                  </span>
                </p>
                {f.note && <p className="text-xs">{f.note}</p>}
                <dl className="text-xs">
                  <Users
                    label="Written by"
                    nodes={f.writes}
                    nameOf={props.nameOf}
                    onPick={onPick}
                  />
                  <Users
                    label="Read by"
                    nodes={f.reads}
                    nameOf={props.nameOf}
                    onPick={onPick}
                  />
                </dl>
                {unused(f) && (
                  <p className="text-xs text-muted-foreground">
                    No node uses it yet
                  </p>
                )}
              </div>
              {offers.nodes[f.at]?.map((a) => {
                const Icon = a.id.startsWith("remove") ? Trash2Icon : PencilIcon
                return (
                  <Button
                    key={a.id}
                    variant="ghost"
                    size="icon-sm"
                    title={a.label}
                    aria-label={`${a.label} ${f.name}`}
                    onClick={() => onAction(f.at, a.id)}
                  >
                    <Icon />
                  </Button>
                )
              })}
            </li>
          ))}
        </ul>
        {offers.nodes["state:"]?.map((a) => (
          <Button
            key={a.id}
            variant="outline"
            className="justify-self-start"
            onClick={() => onAction("state:", a.id)}
          >
            <PlusIcon /> {a.label}
          </Button>
        ))}
        {unclear.length > 0 && (
          <p className="text-xs text-muted-foreground">
            {unclear.join(", ")} may use more of it than is listed here.
          </p>
        )}
      </div>
    </aside>
  )
}
