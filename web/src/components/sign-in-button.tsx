import { LoaderCircleIcon, LogInIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Line } from "@/components/connect"
import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { get, messageOf, send } from "@/lib/api"
import type { Agent, Program } from "@/lib/types"

type Found = { programs: Program[] }

// The page of the maker sends the browser back to a port of the computer agent-dock runs on.
const HERE = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname)

const commandFor = (program: Program, account: string) =>
  account
    ? (program.sign_in_as ?? "").replaceAll("ACCOUNT", account)
    : program.sign_in

/** Asks again and again while the person signs in elsewhere. */
export function useChecking(on: boolean, onChecked: (p: Program[]) => void) {
  useEffect(() => {
    if (!on) return
    const timer = setInterval(() => {
      get<Found>("/programs").then(
        (found) => onChecked(found.programs),
        () => {}
      )
    }, 2000)
    return () => clearInterval(timer)
  }, [on, onChecked])
}

/** Starts the sign-in of the program itself, and opens the page of its maker in a new tab. */
export function SignInButton(props: {
  program: Program
  account: string // empty: the usual one
  onChecked: (programs: Program[]) => void
}) {
  const { program, account, onChecked } = props
  const [busy, setBusy] = useState(false)
  const [link, setLink] = useState<string | null>(null)
  const [tried, setTried] = useState(false)
  const [problem, setProblem] = useState("")
  const waiting = program.signing_in === account
  const command = commandFor(program, account)

  async function start() {
    // Opened on the click itself: later the browser would block it.
    const tab = window.open("", "_blank")
    setBusy(true)
    setProblem("")
    try {
      const found = await send<Found & { link: string | null }>(
        "POST",
        `/programs/${program.id}/sign-in`,
        { account }
      )
      setLink(found.link)
      setTried(true)
      if (tab && found.link) {
        tab.opener = null
        tab.location.href = found.link
      } else tab?.close()
      onChecked(found.programs)
    } catch (error) {
      tab?.close()
      setProblem(messageOf(error))
    }
    setBusy(false)
  }

  async function cancel() {
    try {
      const found = await send<Found>(
        "POST",
        `/programs/${program.id}/sign-in/cancel`,
        {}
      )
      setTried(false)
      onChecked(found.programs)
    } catch (error) {
      setProblem(messageOf(error))
    }
  }

  if (!HERE)
    return (
      <div className="grid gap-2">
        <p className="text-muted-foreground">
          Your browser is on another computer than agent-dock, so the sign-in
          cannot start here. Run this once in a terminal over there:
        </p>
        <Line text={command} />
      </div>
    )
  return (
    <div className="grid justify-items-start gap-2">
      {waiting ? (
        <>
          <p className="flex items-center gap-2">
            <LoaderCircleIcon className="size-4 shrink-0 animate-spin motion-reduce:animate-none" />
            {link
              ? "Finish signing in, in the tab that opened."
              : "Finish signing in, in the browser window that opened."}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            {link && (
              <a
                href={link}
                target="_blank"
                rel="noreferrer"
                className="text-primary underline underline-offset-3"
              >
                Open the sign-in page again
              </a>
            )}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void cancel()}
            >
              Cancel
            </Button>
          </div>
        </>
      ) : (
        <>
          {tried && !busy && (
            <p className="text-warn">
              The sign-in ended before it was finished. Try again.
            </p>
          )}
          <Button type="button" disabled={busy} onClick={() => void start()}>
            {busy ? (
              <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" />
            ) : (
              <LogInIcon />
            )}
            {busy ? "Opening…" : `Sign in to ${program.account}`}
          </Button>
        </>
      )}
      <Problem>{problem}</Problem>
      {(tried || problem) && (
        <details className="w-full text-xs text-muted-foreground">
          <summary className="cursor-pointer">It does not work</summary>
          <div className="mt-2 grid gap-2">
            Run this in a terminal on this computer instead:
            <Line text={command} />
          </div>
        </details>
      )}
    </div>
  )
}

/** Above an agent whose account nobody signed in to yet. */
export function NotSignedIn(props: { needs: NonNullable<Agent["sign_in"]> }) {
  const { needs } = props
  const [programs, setPrograms] = useState<Program[]>([])
  useEffect(() => {
    get<Found>("/programs").then(
      (found) => setPrograms(found.programs),
      () => {}
    )
  }, [])
  const program = programs.find((p) => p.id === needs.program)
  const done =
    !!program &&
    (needs.account
      ? program.accounts.includes(needs.account)
      : !!program.signed_in)
  useChecking(!!program && !done, setPrograms)
  if (!program || done) return null
  return (
    <div className="grid gap-2 border-b px-4 py-3 text-sm">
      <p>
        Nobody is signed in to {program.account}
        {needs.account && ` as ${needs.account}`} yet.
      </p>
      <SignInButton
        program={program}
        account={needs.account}
        onChecked={setPrograms}
      />
    </div>
  )
}
