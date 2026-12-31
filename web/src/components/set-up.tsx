// An agent with code from elsewhere: nothing of it is installed or run before a person presses Set up.
import {
  DownloadIcon,
  LoaderCircleIcon,
  SquareIcon,
  WrenchIcon,
} from "lucide-react"
import { useEffect, useState, type ReactNode } from "react"

import { UseAnotherModel } from "@/components/ai-model"
import { Problem } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { filePath, get, messageOf, of, send } from "@/lib/api"
import { dock } from "@/lib/dock"
import type { Edited, FileChange } from "@/lib/edits"
import { bytes, money } from "@/lib/format"
import { linkTo } from "@/lib/route"
import type { Agent, Key, Maker, SetUpJob, Waits } from "@/lib/types"
import { useWatched } from "@/lib/watched"

const dollars = (amount: number) => money({ amount, currency: "USD" })

type Found = { changes: FileChange[]; clash: string | null; check?: unknown }

export function SetUp({ agent }: { agent: Agent }) {
  useWatched(dock)
  const { id } = agent
  const [doing, setDoing] = useState(false) // a press is on its way
  const [wrong, setWrong] = useState("")
  const look = dock.look(id)
  const { who, repair } = useRepair(id)
  const job = dock.setUpOf(id)
  const lacks = look?.inside?.missing ?? []
  const others = useOtherAI(lacks)
  const [use, setUse] = useState("") // the key of another AI; empty keeps its own
  // One may be under way from before this page was loaded.
  useEffect(() => void dock.followSetUp(id), [id])

  const act = async (work: () => Promise<unknown>) => {
    setDoing(true)
    setWrong("")
    try {
      await work()
    } catch (error) {
      setWrong(messageOf(error))
    }
    setDoing(false)
  }
  const save = () => saveRepair(id)

  if (job?.doing === "repairing")
    return (
      <Middle>
        <Spinner />
        <p role="status">
          Repairing it, try {job.round} of {job.most}…
        </p>
        <p className="text-xs wrap-anywhere text-muted-foreground">
          {job.problem}
        </p>
        <p className="text-xs text-muted-foreground">
          {job.by}
          {job.cost !== null && ` · ${dollars(job.cost)}`}
        </p>
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            disabled={doing}
            onClick={() => void act(() => dock.stopSetUp(id))}
          >
            <SquareIcon /> Stop
          </Button>
          <button
            type="button"
            className="underline underline-offset-3"
            onClick={() => dock.watchSetUp(id)}
          >
            Watch
          </button>
        </div>
        <Problem>{wrong}</Problem>
      </Middle>
    )
  if (job?.doing === "loading" || look?.busy)
    return (
      <Middle>
        <Spinner />
        <p role="status">Installing its packages and loading it…</p>
        <Did what={job?.did} />
      </Middle>
    )
  if (job?.end === "repaired")
    return (
      <Middle>
        <p role="status">
          {job.left?.length ? "It loads now" : "It works now"}
        </p>
        <p className="text-xs text-muted-foreground">
          {job.files.length === 1 ? "1 file" : `${job.files.length} files`}{" "}
          changed{job.cost !== null && ` · ${dollars(job.cost)}`}
        </p>
        <Did what={job.did} />
        <OtherAI ai={job.ai} />
        <StillNeeded left={job.left} />
        {dock.canEdit && (
          <div className="flex flex-wrap justify-center gap-2">
            <Button variant="outline" onClick={() => dock.seeChanges(id, true)}>
              See changes
            </Button>
            <Button disabled={doing} onClick={() => void act(save)}>
              Save
            </Button>
          </div>
        )}
        <Problem>{wrong}</Problem>
      </Middle>
    )

  const ended =
    job?.end === "failed" || job?.end === "stopped" ? job : undefined
  const problem = ended?.problem || look?.inside?.problem || ""
  const where = ended?.problem ? ended.where : look?.inside?.where
  const place = where && `${where.file}:${Math.round(where.line)}`
  const waits = look?.inside?.waits
  const asksAI =
    problem &&
    !look?.inside?.needs &&
    who &&
    others.forModel &&
    others.there.length > 0
  const why = ended?.why || (ended?.end === "stopped" ? "Stopped" : "")
  return (
    <Middle>
      {problem ? (
        <p role="alert" className="wrap-anywhere text-destructive">
          {problem}{" "}
          {place && (
            <a
              className="underline underline-offset-3"
              href={linkTo(id, "code", place)}
            >
              {place}
            </a>
          )}
        </p>
      ) : (
        <p>Set up installs its packages and runs its code.</p>
      )}
      {waits && look?.inside?.needs && <Install id={id} waits={waits} />}
      {why && (
        <p className="text-xs wrap-anywhere text-muted-foreground">
          {why}
          {ended!.cost !== null && ` · ${dollars(ended!.cost)}`}
        </p>
      )}
      {dock.canEdit && (
        <>
          {ended?.choice && (
            <FieldChoice
              key={ended.choice.setting}
              id={id}
              {...ended.choice}
              whole={ended.whole}
            />
          )}
          {asksAI && (
            <label className="grid justify-items-center gap-1.5">
              <span className="wrap-anywhere text-warn">
                No value for {lacks.join(", ")}
              </span>
              <NativeSelect
                size="sm"
                aria-label="Its AI"
                value={use}
                onChange={(e) => setUse(e.target.value)}
              >
                <NativeSelectOption value="">
                  Keep its AI, add the key later
                </NativeSelectOption>
                {others.there.map((k) => (
                  <NativeSelectOption key={k.name} value={k.name}>
                    Change its AI to {others.nameOf(k)}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </label>
          )}
          <div className="flex flex-wrap justify-center gap-2">
            {problem && !look?.inside?.needs && who && (
              <Button
                variant="outline"
                disabled={doing}
                onClick={() =>
                  void act(() => repair(!!ended?.whole, use || undefined))
                }
              >
                <WrenchIcon /> Repair with {who}
              </Button>
            )}
            <Button
              disabled={doing}
              onClick={() =>
                void act(() => dock.setUp(id, { whole: ended?.whole }))
              }
            >
              <DownloadIcon /> {problem || ended ? "Try again" : "Set up"}
            </Button>
          </div>
          {problem && !look?.inside?.needs && who && <Limit />}
        </>
      )}
      <Problem>{wrong}</Problem>
    </Middle>
  )
}

const Spinner = () => (
  <LoaderCircleIcon
    aria-hidden
    className="size-6 animate-spin text-primary motion-reduce:animate-none"
  />
)

const Middle = ({ children }: { children: React.ReactNode }) => (
  <div className="mx-auto flex h-full max-w-md flex-col items-center justify-center gap-4 p-6 text-center text-sm">
    {children}
  </div>
)

/** Puts what the coding agent did into the agent, and loads it. */
async function saveRepair(id: string) {
  const found = await get<Found>(of(id, "/ask/changes"))
  // A change of the check of each answer has to be seen first.
  if (found.check) return dock.seeChanges(id, true)
  const unsaved = found.changes.find((c) => {
    const draft = dock.drafts.get(`${id} ${c.path}`)
    return draft && draft.text !== draft.saved
  })
  if (unsaved)
    throw new Error(
      `${unsaved.path} has text in Code that is not saved. Save it there first`
    )
  if (found.changes.length) {
    const shown = Object.fromEntries(
      found.changes.map((c) => [c.path, [c.version, c.becomes]])
    )
    const done = await send<Edited>("POST", of(id, "/ask/save"), { shown })
    dock.dropFiles(
      id,
      done.changes.map((c) => c.path)
    )
    await dock.refresh()
  }
  await dock.setUp(id, { whole: dock.setUpOf(id)?.whole })
}

/** The most that a repair may cost. Only shown beside its button, as nothing else asks a model. */
const Limit = () => (
  <label
    className="flex items-center gap-1.5 text-xs text-muted-foreground"
    title="The most that repairing may cost. With a subscription the cost is not known, so only the tries limit it"
  >
    up to $
    <Input
      type="number"
      min={0}
      max={100}
      step={0.05}
      aria-label="Limit for repairing, in US dollars"
      className="h-7 w-20"
      value={dock.repairLimit}
      onChange={(e) => (dock.repairLimit = e.target.value)}
    />
  </label>
)

/** The coding agent that would repair it, and a press that starts it. */
function useRepair(id: string) {
  const [who, setWho] = useState("")
  useEffect(() => {
    let gone = false
    get<{ choices: { id: string; name: string }[]; choice: string | null }>(
      of(id, "/ask")
    ).then(
      (found) =>
        gone ||
        setWho(found.choices.find((c) => c.id === found.choice)?.name ?? ""),
      () => {} // then there is no button
    )
    return () => void (gone = true)
  }, [id])
  return {
    who,
    repair: (whole: boolean, use?: string, values = false) =>
      dock.setUp(id, { repair: true, whole, values, use }),
  }
}

/** The button for what is big to download. */
function Install({ id, waits }: { id: string; waits: Waits }) {
  const [wrong, setWrong] = useState("")
  const names = [...waits.packages.map((one) => one.name), ...waits.models]
  if (!dock.canEdit) return null
  return (
    <>
      <Button
        size="sm"
        title={names.join(", ")}
        onClick={() => {
          setWrong("")
          dock
            .setUp(id, { whole: true })
            .catch((error) => setWrong(messageOf(error)))
        }}
      >
        <DownloadIcon /> Install {names.slice(0, 2).join(", ")}
        {names.length > 2 && ` and ${names.length - 2} more`}
        {waits.size > 0 && ` (${bytes(waits.size)})`}
      </Button>
      <Problem>{wrong}</Problem>
    </>
  )
}

/** Above the graph of an agent that was seen without its big downloads. */
export function BigDownloads({ id, waits }: { id: string; waits: Waits }) {
  useWatched(dock)
  const { who, repair } = useRepair(id)
  const [wrong, setWrong] = useState("")
  const job = dock.setUpOf(id)
  useEffect(() => void dock.followSetUp(id), [id])
  const run = (work: Promise<unknown>) =>
    void work.catch((error) => setWrong(messageOf(error)))
  let shown: ReactNode
  if (job?.doing)
    shown = (
      <>
        <LoaderCircleIcon
          aria-hidden
          className="size-4 animate-spin text-primary motion-reduce:animate-none"
        />
        <span role="status">Installing…</span>
        <Button
          size="sm"
          variant="outline"
          onClick={() => run(dock.stopSetUp(id))}
        >
          <SquareIcon /> Stop
        </Button>
      </>
    )
  else
    shown = (
      <>
        {job?.end === "failed" && job.problem ? (
          <span role="alert" className="wrap-anywhere text-destructive">
            {job.problem}
          </span>
        ) : (
          <span>To chat, it needs a big download.</span>
        )}
        <Install id={id} waits={waits} />
        {job?.end === "failed" && job.problem && who && dock.canEdit && (
          <>
            <Button
              size="sm"
              variant="outline"
              onClick={() => run(repair(job.whole))}
            >
              <WrenchIcon /> Repair with {who}
            </Button>
            <Limit />
          </>
        )}
      </>
    )
  return (
    <div className="flex flex-wrap items-center gap-3 border-b px-4 py-2 text-sm">
      {shown}
      <Problem>{wrong}</Problem>
    </div>
  )
}

/** Keys of models that are there already, for an agent that lacks one. Only a person chooses another. */
function useOtherAI(names: string[]) {
  const [listed, setListed] = useState<{ keys: Key[]; makers: Maker[] }>()
  useEffect(() => {
    get<{ keys: Key[]; makers: Maker[] }>("/keys").then(setListed, () => {}) // then there is nothing to choose
  }, [])
  const models = listed?.makers.filter((m) => m.models) ?? []
  const there =
    listed?.keys.filter(
      (k) =>
        k.from &&
        !names.includes(k.name) &&
        models.some((m) => m.id === k.maker)
    ) ?? []
  const forModel = names.some((n) =>
    models.some((m) => n === m.variable || n.startsWith(`${m.variable}_`))
  )
  const nameOf = (key: Key) => {
    const maker = models.find((m) => m.id === key.maker)!
    return key.name === maker.variable
      ? maker.name
      : `${maker.name} (${key.name})`
  }
  return { known: !!listed, there, forModel, nameOf }
}

const StillNeeded = ({ left }: { left?: string[] }) =>
  left?.length ? (
    <div className="grid w-full shrink-0 gap-1 text-left">
      <p className="font-medium">Still needed from you</p>
      <ul className="grid list-disc gap-1 pl-5 text-muted-foreground">
        {left.map((one) => (
          <li key={one} className="wrap-anywhere">
            {one}
          </li>
        ))}
      </ul>
    </div>
  ) : null

const LIKELY = {
  input:
    /^(user_?)?(question|query|message|input|text|prompt|request|topic|task)s?$/,
  output:
    /^(final_?)?(answer|reply|response|output|result|report|summary|generation)$/,
}

/** The agent has several fields, and only a person knows which one a message fills, or is the reply. */
function FieldChoice(props: {
  id: string
  setting: "input" | "output"
  fields: string[]
  whole: boolean
}) {
  const { id, setting, fields, whole } = props
  const [field, setField] = useState(
    fields.find((one) => LIKELY[setting].test(one)) ?? ""
  )
  const [doing, setDoing] = useState(false)
  const [wrong, setWrong] = useState("")
  const use = async () => {
    setDoing(true)
    setWrong("")
    try {
      const { version } = await get<{ version: string }>(
        filePath(id, "agent.yaml")
      )
      await send("PUT", of(id, "/settings"), {
        version,
        values: { [setting]: field },
      })
      await dock.refresh()
      await dock.setUp(id, { whole })
    } catch (error) {
      setWrong(messageOf(error))
    }
    setDoing(false)
  }
  return (
    <div className="grid justify-items-center gap-1.5">
      <label htmlFor="field-choice">
        {setting === "input"
          ? "Field the message goes in"
          : "Field that is the reply"}
      </label>
      <div className="flex gap-2">
        <NativeSelect
          id="field-choice"
          value={field}
          onChange={(e) => setField(e.target.value)}
        >
          <NativeSelectOption value="">Choose</NativeSelectOption>
          {fields.map((one) => (
            <NativeSelectOption key={one} value={one}>
              {one}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        <Button disabled={doing || !field} onClick={() => void use()}>
          Use
        </Button>
      </div>
      <Problem>{wrong}</Problem>
    </div>
  )
}

/** What was repaired without a coding agent. */
const Did = ({ what }: { what?: string[] }) =>
  what?.length ? (
    <ul className="grid gap-1 text-xs text-muted-foreground">
      {what.map((one, at) => (
        <li key={at} className="wrap-anywhere">
          {one}
        </li>
      ))}
    </ul>
  ) : null

const OtherAI = ({ ai }: { ai: SetUpJob["ai"] }) =>
  ai ? (
    <span className="text-warn">
      Its AI changed: {ai.from.length > 0 && `${ai.from.join(", ")} → `}
      {ai.to.join(", ")}
    </span>
  ) : null

/** Above an agent that has no value for some names: type them, or have it changed to a key that is there. */
export function MissingValues(props: {
  agent: Agent
  names: string[]
  detail?: string
}) {
  const { agent, names, detail } = props
  const { id } = agent
  useWatched(dock)
  const { who, repair } = useRepair(id)
  const others = useOtherAI(names)
  const { there, forModel } = others
  const [picked, setPicked] = useState("")
  const use = picked || there[0]?.name
  const [doing, setDoing] = useState(false)
  const [wrong, setWrong] = useState("")
  const job = dock.setUpOf(id)
  useEffect(() => void dock.followSetUp(id), [id])
  const act = async (work: () => Promise<unknown>) => {
    setDoing(true)
    setWrong("")
    try {
      await work()
    } catch (error) {
      setWrong(messageOf(error))
    }
    setDoing(false)
  }
  let shown: ReactNode
  if (job?.doing)
    shown = (
      <>
        <span className="flex min-w-0 items-center gap-2">
          <LoaderCircleIcon
            aria-hidden
            className="size-4 animate-spin text-primary motion-reduce:animate-none"
          />
          <span role="status">
            {job.doing === "loading"
              ? "Loading it…"
              : `${job.by || who} is changing it, try ${job.round} of ${job.most}…`}
          </span>
        </span>
        {job.doing === "repairing" && (
          <Button size="sm" variant="ghost" onClick={() => dock.watchSetUp(id)}>
            Watch
          </Button>
        )}
        <Button
          size="sm"
          variant="outline"
          disabled={doing}
          onClick={() => void act(() => dock.stopSetUp(id))}
        >
          <SquareIcon /> Stop
        </Button>
      </>
    )
  else if (job?.end === "repaired")
    shown = (
      <>
        <span role="status">
          Changed and loaded{job.why && `. ${job.why}`}
          {job.cost !== null && ` · ${dollars(job.cost)}`}
        </span>
        <OtherAI ai={job.ai} />
        <StillNeeded left={job.left} />
        <Button
          size="sm"
          variant="outline"
          onClick={() => dock.seeChanges(id, true)}
        >
          See changes
        </Button>
        <Button
          size="sm"
          disabled={doing}
          onClick={() => void act(() => saveRepair(id))}
        >
          Save
        </Button>
      </>
    )
  else
    shown = (
      <>
        <span className="wrap-anywhere text-warn">
          Needs {names.join(", ")}
        </span>
        <Button
          size="sm"
          variant="outline"
          nativeButton={false}
          render={<a href={linkTo(id, "settings", "variables")} />}
        >
          Fill in
        </Button>
        {forModel && dock.kindOf(agent).connects && <UseAnotherModel id={id} />}
        {who && (forModel ? there.length > 0 : others.known) && (
          <details className="text-xs">
            <summary className="cursor-pointer font-medium text-muted-foreground hover:text-foreground">
              Rewrite code with {who}…
            </summary>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {forModel && (
                <NativeSelect
                  size="sm"
                  aria-label="Use another key"
                  value={use}
                  onChange={(e) => setPicked(e.target.value)}
                >
                  {there.map((k) => (
                    <NativeSelectOption key={k.name} value={k.name}>
                      Use {others.nameOf(k)}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              )}
              <Button
                size="sm"
                variant="outline"
                disabled={doing}
                onClick={() =>
                  void act(() =>
                    repair(false, forModel ? use : undefined, true)
                  )
                }
              >
                <WrenchIcon /> Change it with {who}
              </Button>
              <Limit />
            </div>
          </details>
        )}
        {(job?.end === "failed" || job?.end === "stopped") && job.why && (
          <span
            role="alert"
            className="basis-full wrap-anywhere text-destructive"
          >
            {job.why}
          </span>
        )}
        {detail && (
          <details className="basis-full text-xs text-muted-foreground">
            <summary className="cursor-pointer">What happened</summary>
            <span className="wrap-anywhere">{detail}</span>
          </details>
        )}
      </>
    )
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b px-4 py-2 text-sm">
      {shown}
      <Problem>{wrong}</Problem>
    </div>
  )
}
