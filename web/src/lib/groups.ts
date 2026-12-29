/** What belongs together, in the order of the names, with Models first and Other last. */
export function groupsOf<T extends { name: string; group: string }>(
  all: T[]
): [string, T[]][] {
  const found = new Map<string, T[]>()
  for (const one of all)
    found.set(one.group, [...(found.get(one.group) ?? []), one])
  const place = (name: string) =>
    name === "Models" ? 0 : name === "Other" ? 2 : 1
  return [...found].sort(
    ([a], [b]) => place(a) - place(b) || a.localeCompare(b)
  )
}
