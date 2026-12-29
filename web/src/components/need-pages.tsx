// The pages that the services of an agent have themselves, such as the browser of a database.
import { ExternalLinkIcon } from "lucide-react"
import { useState } from "react"

import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"

export type NeedPage = {
  name: string
  title: string
  port: number // in its container
  address: string // on the computer that runs Agent dock
}
type SignIn = { user: string | null; password: string | null }

export function NeedPages({ id, pages }: { id: string; pages: NeedPage[] }) {
  const [shown, setShown] = useState<(NeedPage & SignIn) | null>(null)
  const [problem, setProblem] = useState("")
  if (!dock.canEdit || !pages.length) return null
  const open = async (page: NeedPage) => {
    setProblem("")
    try {
      const signIn = await send<SignIn>("POST", of(id, "/needs/sign-in"), {
        name: page.name,
      })
      setShown({ ...page, ...signIn })
    } catch (error) {
      setProblem(messageOf(error))
    }
  }
  const several = (page: NeedPage) =>
    pages.filter((one) => one.name === page.name).length > 1
  return (
    <>
      <Problem>{problem}</Problem>
      <div className="flex flex-wrap gap-2">
        {pages.map((page) => (
          <Button
            key={page.address}
            variant="outline"
            size="sm"
            onClick={() => void open(page)}
          >
            <ExternalLinkIcon /> Page of {page.title}
            {several(page) ? `, ${page.port}` : ""}
          </Button>
        ))}
      </div>
      {shown && (
        <p className="text-sm wrap-anywhere">
          <a
            className="text-primary underline underline-offset-3"
            href={shown.address}
            target="_blank"
            rel="noreferrer"
          >
            Open {shown.title}
          </a>{" "}
          on the computer that runs Agent dock.
          {shown.user && (
            <>
              {" "}
              User <code className="font-mono">{shown.user}</code>.
            </>
          )}
          {shown.password && (
            <>
              {" "}
              Password <code className="font-mono">{shown.password}</code>
            </>
          )}
        </p>
      )}
    </>
  )
}
