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
}
type SignIn = { url: string; user: string | null; password: string | null }

export function NeedPages({ id, pages }: { id: string; pages: NeedPage[] }) {
  const [shown, setShown] = useState<(NeedPage & SignIn) | null>(null)
  const [problem, setProblem] = useState("")
  if (!dock.canEdit || !pages.length) return null
  const open = async (page: NeedPage) => {
    setProblem("")
    // Opened here, as a browser refuses a window that comes later than the click.
    const tab = window.open("", "_blank")
    try {
      const signIn = await send<SignIn>("POST", of(id, "/needs/sign-in"), {
        name: page.name,
        port: page.port,
      })
      if (tab) {
        tab.opener = null
        tab.location.replace(signIn.url)
      }
      setShown({ ...page, ...signIn })
    } catch (error) {
      tab?.close()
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
            key={`${page.name} ${page.port}`}
            variant="outline"
            size="sm"
            onClick={() => void open(page)}
          >
            <ExternalLinkIcon /> Page of {page.title}
            {several(page) ? `, ${page.port}` : ""}
          </Button>
        ))}
      </div>
      {shown?.password && (
        <p className="text-sm wrap-anywhere">
          {shown.title} asks to sign in.{" "}
          {shown.user && (
            <>
              User <code className="font-mono">{shown.user}</code>,{" "}
            </>
          )}
          password <code className="font-mono">{shown.password}</code>
        </p>
      )}
    </>
  )
}
