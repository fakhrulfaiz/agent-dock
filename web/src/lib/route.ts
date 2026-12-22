import { useSyncExternalStore } from "react"

export type Tab =
  "graph" | "work" | "code" | "runs" | "tests" | "versions" | "settings"

/** The address of a part of the page. `rest` is a file with its line, or a run. */
export const linkTo = (id: string, tab?: Tab, rest?: string) =>
  ["#/a", id, tab, rest]
    .filter((part) => part !== undefined)
    .map((part, i) => (i ? encodeURIComponent(part) : part))
    .join("/")

export const go = (hash: string) => {
  location.hash = hash
}

const onHash = (change: () => void) => {
  addEventListener("hashchange", change)
  return () => removeEventListener("hashchange", change)
}

export function useRoute() {
  const hash = useSyncExternalStore(onHash, () => location.hash)
  const [, page = "", id = "", tab = "", rest = ""] = hash
    .split("/")
    .map((part) => {
      try {
        return decodeURIComponent(part)
      } catch {
        return part
      }
    })
  return { page, id, tab, rest }
}
