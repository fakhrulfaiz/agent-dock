import { ChevronRightIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Card, Problem } from "@/components/form"
import { Reply } from "@/components/markdown"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { get, messageOf, of } from "@/lib/api"

type Skill = {
  id: string
  title: string
  about: string
  text: string
  used: boolean
}

/** What Agent dock teaches a coding agent. With an agent, those it gets for that one come first. */
export function Skills({ id, version }: { id?: string; version?: string }) {
  const [skills, setSkills] = useState<Skill[] | null>(null)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    get<{ skills: Skill[] }>(id ? of(id, "/skills") : "/skills").then(
      (found) => setSkills(found.skills),
      (error) => setProblem(messageOf(error))
    )
  }, [id, version])
  if (!skills) return <Problem>{problem}</Problem>
  return (
    <Card title="Skills" className="gap-0 p-0">
      <ul className="divide-y">
        {skills.map((one) => (
          <li key={one.id}>
            <Collapsible>
              <CollapsibleTrigger
                title={one.about}
                className="group flex w-full items-center gap-2 px-4 py-2.5 text-left text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
              >
                <ChevronRightIcon
                  aria-hidden
                  className="size-4 shrink-0 text-muted-foreground transition-transform group-aria-expanded:rotate-90"
                />
                <span className="min-w-0 flex-1 truncate">{one.title}</span>
                {one.used && <span className="text-xs text-ok">Used here</span>}
              </CollapsibleTrigger>
              <CollapsibleContent className="grid gap-3 px-4 pb-4 pl-10 text-sm">
                <p className="text-muted-foreground">{one.about}</p>
                <Reply text={one.text} />
              </CollapsibleContent>
            </Collapsible>
          </li>
        ))}
      </ul>
    </Card>
  )
}
