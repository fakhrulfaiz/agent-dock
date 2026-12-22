import { XIcon } from "lucide-react"

import { Button } from "@/components/ui/button"
import type { Agent, Crew, GraphNode, Tool } from "@/lib/types"

const KINDS: Record<string, string> = {
  function: "Function",
  tools: "Tools",
  graph: "Graph",
  chain: "Chain",
  person: "Member",
  task: "Task",
  step: "Step",
}

function Text({ label, text }: { label: string; text?: string | null }) {
  if (!text) return null
  return (
    <section>
      <h4 className="mb-1 text-xs font-medium text-muted-foreground">
        {label}
      </h4>
      <p className="text-sm wrap-break-word whitespace-pre-wrap">{text}</p>
    </section>
  )
}

function Tools({ tools }: { tools: Tool[] }) {
  return tools.map((t) => (
    <section key={t.name}>
      <h4 className="font-mono text-xs font-semibold">{t.name}</h4>
      <p className="text-sm">{t.description}</p>
      <dl className="mt-1 grid gap-0.5 text-xs text-muted-foreground">
        {t.args.map((a) => (
          <div key={a.name}>
            <dt className="inline font-mono text-foreground">{a.name}</dt>{" "}
            <dd className="inline">
              {a.type}
              {a.default !== null && ` = ${a.default}`} {a.description}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  ))
}

export function NodeDetails(props: {
  agent: Agent
  node: GraphNode
  crew?: Crew
  onClose: () => void
}) {
  const { node, crew } = props
  const at = Number(node.id.split("-")[1])
  const member = node.kind === "person" ? crew?.members[at] : undefined
  const task = node.kind === "task" ? crew?.tasks[at] : undefined
  const place = node.file ? `${node.file}:${node.line}` : ""
  return (
    <aside
      aria-label="Details"
      className="absolute inset-y-0 right-0 z-10 flex w-[min(26rem,90%)] flex-col border-l bg-card shadow-lg"
    >
      <header className="flex items-start gap-2 border-b p-3">
        <div className="min-w-0 flex-1">
          <h3 className="text-sm font-semibold wrap-break-word">
            {node.title ?? node.id}
          </h3>
          <p className="text-xs text-muted-foreground">
            {KINDS[node.kind] ?? node.kind}
            {place && " · "}
            {place && (
              <a
                className="text-primary hover:underline"
                href={`/#/a/${encodeURIComponent(props.agent.id)}/code/${encodeURIComponent(place)}`}
              >
                {place}
              </a>
            )}
          </p>
        </div>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Close details"
          onClick={props.onClose}
        >
          <XIcon />
        </Button>
      </header>
      <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] content-start gap-4 overflow-y-auto p-3">
        {member && (
          <>
            <Text label="Goal" text={member.goal} />
            <Text label="Backstory" text={member.backstory} />
            <Text label="Model" text={member.model} />
            <Tools tools={member.tools} />
          </>
        )}
        {task && (
          <>
            <Text label="Description" text={task.description} />
            <Text label="Expected output" text={task.expected_output} />
            <Text
              label="Done by"
              text={
                (task.agent !== null && crew?.members[task.agent]?.role) ||
                `chosen by the ${crew?.process} process`
              }
            />
            <Text
              label="Gets the results of"
              text={task.context.map((c) => `Task ${c + 1}`).join(", ")}
            />
            <Tools tools={task.tools} />
          </>
        )}
        {node.prompts?.map((p, i) => (
          <Text key={i} label={`Prompt ${p.name}`} text={p.text} />
        ))}
        {node.kind === "tools" && <Tools tools={node.tools ?? []} />}
        {node.source && (
          <section>
            <h4 className="mb-1 text-xs font-medium text-muted-foreground">
              Source
            </h4>
            <pre
              tabIndex={0}
              className="overflow-x-auto rounded-md bg-muted p-2 text-xs leading-5"
            >
              {node.source}
            </pre>
          </section>
        )}
        <Text label="From" text={node.from} />
      </div>
    </aside>
  )
}
