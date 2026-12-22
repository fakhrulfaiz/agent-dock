import { CheckIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Line } from "@/components/connect"
import { Field } from "@/components/form"
import { KeyChoice } from "@/components/key-choice"
import { Input } from "@/components/ui/input"
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select"
import { get } from "@/lib/api"
import { idFrom, type NewAgent } from "@/lib/new-agent"
import type { Key, Program } from "@/lib/types"

/** How a coding agent gets its account: with an API key, or as the person is signed in on that computer. */
export function SignInTo(props: {
  form: NewAgent
  set: (change: Partial<NewAgent>) => void
  onChecked: (programs: Program[]) => void
  program: Program
  secret: string
  onSecret: (value: string) => void
}) {
  const { form, set, program } = props
  const [keys, setKeys] = useState<Key[]>([])
  const [naming, setNaming] = useState(false) // a new key that has no name yet
  useEffect(() => {
    get<{ keys: Key[] }>("/keys").then(
      (found) => setKeys(found.keys),
      () => {} // then only the shared key can be chosen, and saving says what is wrong
    )
  }, [])
  const chosen = form.keyName || program.key
  const isSet = form.keyName
    ? keys.some((k) => k.name === chosen && k.from)
    : !!program.key_from
  const mine = (
    <Accounts
      key={program.id}
      program={program}
      value={form.account}
      onChange={(account) => set({ account })}
      onChecked={props.onChecked}
    />
  )
  if (!program.key && program.sign_in_as) return mine
  const once = (
    <p className="text-sm text-muted-foreground">
      It uses your own sign-in. If you have not signed in yet, run this once in
      a terminal:{" "}
      <code className="font-mono text-xs text-foreground">
        {program.sign_in}
      </code>
    </p>
  )
  if (!program.key) return once
  return (
    <fieldset className="grid gap-3">
      <legend className="mb-1.5 text-xs font-medium text-muted-foreground">
        Sign in
      </legend>
      <div className="flex flex-wrap gap-4 text-sm">
        {(
          [
            [false, `My own ${program.account} sign-in`],
            [true, "With an API key"],
          ] as const
        ).map(([value, label]) => (
          <label key={label} className="flex items-center gap-2">
            <input
              type="radio"
              name="sign-in"
              className="size-4 accent-primary"
              checked={form.withKey === value}
              onChange={() => set({ withKey: value })}
            />
            {label}
          </label>
        ))}
      </div>
      {form.withKey && (
        <div className="grid gap-1.5">
          <span className="text-xs font-medium text-muted-foreground">
            Which key
          </span>
          <KeyChoice
            key={`${program.id} ${keys.length}`}
            variable={program.key}
            keys={keys}
            value={naming ? "" : chosen}
            onChange={(name) => {
              setNaming(!name)
              props.onSecret("")
              set({ keyName: name === program.key ? "" : name })
            }}
          />
        </div>
      )}
      {form.withKey ? (
        <Field
          label="API key"
          note={
            isSet
              ? `${chosen} is already set. Leave this empty to use it.`
              : "Saved encrypted, and never shown again."
          }
        >
          {(id) => (
            <div className="flex flex-wrap items-center gap-3">
              <Input
                id={id}
                type="password"
                autoComplete="new-password"
                required={!isSet}
                placeholder="Paste the key"
                className="min-w-0 flex-1 basis-56 font-mono text-xs"
                value={props.secret}
                onChange={(e) => props.onSecret(e.target.value)}
              />
              <a
                href={program.key_page}
                target="_blank"
                rel="noreferrer"
                className="text-sm text-primary underline underline-offset-3"
              >
                Get a key
              </a>
            </div>
          )}
        </Field>
      ) : program.sign_in_as ? (
        mine
      ) : (
        once
      )}
    </fieldset>
  )
}

const OTHER = "+"

/** Which of a person's own accounts. They sign in to each with the program itself, in a terminal. */
function Accounts(props: {
  program: Program
  value: string
  onChange: (account: string) => void
  onChecked: (programs: Program[]) => void
}) {
  const { program, value, onChange, onChecked } = props
  const [adding, setAdding] = useState(
    () => value !== "" && !program.accounts.includes(value)
  )
  const [label, setLabel] = useState(value)
  const ready = value
    ? program.accounts.includes(value)
    : !adding && program.signed_in
  const waits = !ready && (value !== "" || !adding)
  useEffect(() => {
    if (!waits) return
    // The person signs in elsewhere meanwhile.
    const timer = setInterval(() => {
      get<{ programs: Program[] }>("/programs").then(
        (found) => onChecked(found.programs),
        () => {}
      )
    }, 3000)
    return () => clearInterval(timer)
  }, [waits, onChecked])
  const command = value
    ? (program.sign_in_as ?? "").replaceAll("ACCOUNT", value)
    : program.sign_in
  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap gap-2">
        <NativeSelect
          aria-label={`${program.account} account`}
          value={adding ? OTHER : value}
          onChange={(e) => {
            const next = e.target.value
            setAdding(next === OTHER)
            setLabel("")
            onChange(next === OTHER ? "" : next)
          }}
        >
          <NativeSelectOption value="">My usual account</NativeSelectOption>
          {program.accounts
            .filter((name) => !adding || name !== value)
            .map((name) => (
              <NativeSelectOption key={name} value={name}>
                {name}
              </NativeSelectOption>
            ))}
          <NativeSelectOption value={OTHER}>
            Another account…
          </NativeSelectOption>
        </NativeSelect>
        {adding && (
          <Input
            required
            maxLength={30}
            aria-label="Name of the account"
            placeholder="A name for it, such as work"
            className="min-w-0 flex-1 basis-40"
            value={label}
            onChange={(e) => {
              const name = idFrom(e.target.value)
              e.target.setCustomValidity(
                e.target.value.trim() && !name ? "Use letters or digits" : ""
              )
              setLabel(e.target.value)
              onChange(name)
            }}
          />
        )}
      </div>
      <div role="status" className="grid gap-2 text-sm">
        {ready && (
          <p className="flex items-center gap-1.5 text-ok">
            <CheckIcon className="size-4" /> Signed in
          </p>
        )}
        {waits && (
          <>
            <p className="text-muted-foreground">
              Not signed in yet. Run this once in a terminal on the computer
              agent-dock runs on, and choose this account in the browser:
            </p>
            <Line text={command} />
          </>
        )}
      </div>
    </div>
  )
}
