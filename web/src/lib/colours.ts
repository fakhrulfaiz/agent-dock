// Colours for the few languages that agents are written in.
const WORDS: Record<string, string> = {
  python:
    "False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda match case nonlocal not or pass raise return try while with yield",
  yaml: "true false null",
  toml: "true false",
}
const LANGUAGES: Record<string, string> = {
  py: "python",
  yaml: "yaml",
  yml: "yaml",
  toml: "toml",
}
export const languageOf = (path: string) =>
  LANGUAGES[path.split(".").pop() ?? ""] ?? ""

const known = new Map<string, RegExp>()
function pattern(language: string) {
  let found = known.get(language)
  if (!found) {
    found = new RegExp(
      [
        "(?<comment>#[^\\n]*)",
        "(?<string>\"\"\"[^]*?(?:\"\"\"|(?![^]))|'''[^]*?(?:'''|(?![^]))|\"(?:\\\\.|[^\"\\\\\\n])*\"?|'(?:\\\\.|[^'\\\\\\n])*'?)",
        language === "python"
          ? "(?<name>(?<=\\b(?:def|class)\\s+)\\w+|@[\\w.]+)"
          : "(?<name>(?<=^\\s*(?:- )?)[\\w.-]+(?=\\s*[:=])|^\\[.*\\]$)",
        `(?<word>\\b(?:${WORDS[language].split(" ").join("|")})\\b)`,
        "(?<number>\\b\\d[\\w.]*\\b)",
      ].join("|"),
      "gm"
    )
    known.set(language, found)
  }
  return found
}

/** The text in pieces, each with what it is, or "" for the rest. */
export function pieces(text: string, language: string): [string, string][] {
  if (!language || text.length > 100_000) return [["", text]]
  const found: [string, string][] = []
  let at = 0
  for (const match of text.matchAll(pattern(language))) {
    if (match.index > at) found.push(["", text.slice(at, match.index)])
    const kind = Object.entries(match.groups!).find(([, v]) => v !== undefined)
    found.push([kind![0], match[0]])
    at = match.index + match[0].length
  }
  found.push(["", text.slice(at)])
  return found
}
