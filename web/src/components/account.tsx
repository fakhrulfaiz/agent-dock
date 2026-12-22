import { CheckIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Field } from "@/components/form"
import { KeyChoice } from "@/components/key-choice"
import { SignInButton, useChecking } from "@/components/sign-in-button"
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

/** Which of a person's own accounts. They sign in to each with the program itself. */
export function Accounts(props: {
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
  const [again, setAgain] = useState(false)
  useChecking(waits || program.signing_in !== null, onChecked)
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
            setAgain(false)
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
          <div className="flex flex-wrap items-center gap-3">
            <p className="flex items-center gap-1.5 text-ok">
              <CheckIcon className="size-4" /> Signed in
            </p>
            {!again && (
              <button
                type="button"
                className="text-muted-foreground underline underline-offset-3 hover:text-foreground"
                onClick={() => setAgain(true)}
              >
                It does not work any more
              </button>
            )}
          </div>
        )}
        {ready && again && (
          <SignInButton
            key={value}
            again
            program={program}
            account={value}
            onChecked={onChecked}
          />
        )}
        {waits && (
          <>
            {value && (
              <p className="text-muted-foreground">
                In the browser, choose the account that you want as {value}.
              </p>
            )}
            <SignInButton
              key={value}
              program={program}
              account={value}
              onChecked={onChecked}
            />
          </>
        )}
      </div>
    </div>
  )
}
