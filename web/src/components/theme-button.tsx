import { MoonIcon, SunIcon } from "lucide-react"
import { useSyncExternalStore } from "react"

import { Button } from "@/components/ui/button"
import { theme } from "@/lib/theme"

export function ThemeButton(props: { className?: string }) {
  const dark = useSyncExternalStore(theme.watch, theme.isDark)
  const label = dark ? "Use light colours" : "Use dark colours"
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={label}
      title={label}
      className={props.className}
      onClick={theme.toggle}
    >
      {dark ? <SunIcon /> : <MoonIcon />}
    </Button>
  )
}
