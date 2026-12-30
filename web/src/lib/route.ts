import { useSyncExternalStore } from "react"

export type Tab =
  | "graph"
  | "harness"
  | "work"
  | "code"
  | "app"
  | "runs"
  | "tests"
  | "data"
  | "versions"
  | "settings"
  | "publish"
  | "share"

/** The address of a part of the page. `rest` is a file with its line, or a run. */
export const linkTo = (id: string, tab?: Tab, rest?: string) =>
  ["#/a", id, tab, rest]
    .filter((part) => part !== undefined)
    .map((part, i) => (i ? encodeURIComponent(part) : part))
    .join("/")

/** `quiet`: in place of the address before, so that Back does not go through each letter typed. */
export const go = (hash: string, quiet = false) => {
  if (quiet) location.replace(hash)
  else location.hash = hash
}

const onHash = (change: () => void) => {
  addEventListener("hashchange", change)
  return () => removeEventListener("hashchange", change)
}

export function useRoute() {
  const hash = useSyncExternalStore(onHash, () => location.hash)
  const [path, query = ""] = hash.split("?")
  const [, page = "", id = "", tab = "", rest = ""] = path
    .split("/")
    .map((part) => {
      try {
        return decodeURIComponent(part)
      } catch {
        return part
      }
    })
  return { page, id, tab, rest, query }
}
