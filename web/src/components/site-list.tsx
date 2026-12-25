import { PlusIcon, XIcon } from "lucide-react"
import { useState } from "react"

import { Field } from "@/components/form"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

/** The addresses an agent may reach, one to a row. */
export function SiteList(props: {
  sites: string[]
  disabled: boolean
  onChange: (sites: string[]) => void
}) {
  const [typed, setTyped] = useState("")
  const add = () => {
    const more = typed
      .split(/[\s,]+/)
      .filter((v) => v && !props.sites.includes(v))
    if (more.length) props.onChange([...props.sites, ...more])
    setTyped("")
  }
  return (
    <Field label="Addresses">
      {(id) => (
        <div className="grid gap-1">
          {props.sites.map((site) => (
            <div key={site} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate font-mono text-xs">
                {site}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                title="Remove"
                aria-label={`Remove ${site}`}
                disabled={props.disabled}
                onClick={() =>
                  props.onChange(props.sites.filter((one) => one !== site))
                }
              >
                <XIcon />
              </Button>
            </div>
          ))}
          <div className="flex items-center gap-2">
            <Input
              id={id}
              className="font-mono text-xs"
              value={typed}
              placeholder="api.deepseek.com, *.github.com"
              disabled={props.disabled}
              onChange={(e) => setTyped(e.target.value)}
              // Also what was typed and not added is saved.
              onBlur={add}
              onKeyDown={(e) => {
                if (e.key !== "Enter") return
                e.preventDefault()
                add()
              }}
            />
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              title="Add"
              aria-label="Add the address"
              disabled={props.disabled || !typed.trim()}
              onClick={add}
            >
              <PlusIcon />
            </Button>
          </div>
        </div>
      )}
    </Field>
  )
}
