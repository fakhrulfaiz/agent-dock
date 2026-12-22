import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { dock } from "@/lib/dock"
import { useWatched } from "@/lib/watched"

export function SignIn() {
  const { refused } = useWatched(dock)
  const [value, setValue] = useState("")
  return (
    <main className="grid min-h-svh place-items-center p-4">
      <form
        className="grid w-full max-w-xs gap-3 rounded-xl border bg-card p-5 shadow-xs"
        onSubmit={(e) => {
          e.preventDefault()
          if (value.trim()) void dock.signIn(value.trim())
        }}
      >
        <h1 className="text-lg font-semibold">Agent dock</h1>
        <label className="grid gap-1.5 text-sm text-muted-foreground">
          Token
          <Input
            type="password"
            autoComplete="off"
            autoFocus
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        </label>
        {refused && (
          <p role="alert" className="text-sm text-destructive">
            {refused}
          </p>
        )}
        <p className="text-xs text-muted-foreground">
          The value of DOCK_TOKEN, which you set before you started agent-dock.
        </p>
        <Button type="submit">Open</Button>
      </form>
    </main>
  )
}
