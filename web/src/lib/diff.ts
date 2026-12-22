// What is different between two texts, line by line, as the changes of a coding agent are shown.
import type { Change } from "./types"

const AROUND = 3 // unchanged lines shown beside a change

export function changeOf(
  path: string,
  before: string,
  after: string,
  isNew: boolean
): Change {
  const split = (text: string) => {
    const lines = text.replaceAll("\r\n", "\n").split("\n")
    if (lines.at(-1) === "") lines.pop()
    return lines
  }
  const a = split(before)
  const b = split(after)
  let start = 0
  while (start < a.length && start < b.length && a[start] === b[start])
    start += 1
  let tail = 0
  while (
    tail < Math.min(a.length, b.length) - start &&
    a[a.length - 1 - tail] === b[b.length - 1 - tail]
  )
    tail += 1

  // The longest lines in common of what is between.
  const x = a.slice(start, a.length - tail)
  const y = b.slice(start, b.length - tail)
  const best = Array.from({ length: x.length + 1 }, () =>
    new Array<number>(y.length + 1).fill(0)
  )
  for (let i = x.length - 1; i >= 0; i -= 1)
    for (let j = y.length - 1; j >= 0; j -= 1)
      best[i][j] =
        x[i] === y[j]
          ? best[i + 1][j + 1] + 1
          : Math.max(best[i + 1][j], best[i][j + 1])
  const rows: string[] = a.slice(0, start).map((l) => ` ${l}`)
  let i = 0
  let j = 0
  while (i < x.length || j < y.length) {
    if (i < x.length && j < y.length && x[i] === y[j]) {
      rows.push(` ${x[i]}`)
      i += 1
      j += 1
    } else if (
      i < x.length &&
      (j >= y.length || best[i + 1][j] >= best[i][j + 1])
    ) {
      rows.push(`-${x[i]}`)
      i += 1
    } else {
      rows.push(`+${y[j]}`)
      j += 1
    }
  }
  rows.push(...a.slice(a.length - tail).map((l) => ` ${l}`))

  const near = (at: number) =>
    rows
      .slice(Math.max(0, at - AROUND), at + AROUND + 1)
      .some((row) => row[0] !== " ")
  const shown: string[] = []
  let now = 0
  let open = false
  rows.forEach((row, at) => {
    if (row[0] !== "-") now += 1
    if (!near(at)) {
      open = false
      return
    }
    if (!open && at > 0) shown.push(`@@ line ${row[0] === "-" ? now + 1 : now}`)
    open = true
    shown.push(row)
  })
  return {
    path,
    new: isNew,
    added: rows.filter((r) => r[0] === "+").length,
    removed: rows.filter((r) => r[0] === "-").length,
    text: shown.join("\n"),
  }
}
