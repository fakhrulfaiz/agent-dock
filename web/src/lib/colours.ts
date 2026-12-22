// Colours for the few languages that agents are written in.
const WORDS: Record<string, string> = {
  python:
    "False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda match case nonlocal not or pass raise return try while with yield",
  yaml: "true false null",
  toml: "true false",
  go: "break case chan const continue default defer else fallthrough false for func go goto if import interface iota map nil package range return select struct switch true type var",
  javascript:
    "abstract as async await break case catch class const continue default delete do else enum export extends false finally for from function if implements import in instanceof interface let new null of private public readonly return static super switch this throw true try type typeof undefined var void while yield",
  rust: "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait true type unsafe use where while",
  java: "abstract boolean break byte case catch char class const continue default do double else enum extends false final finally float for if implements import instanceof int interface long new null package private protected public record return short static super switch synchronized this throw throws true try var void while",
}
const SLASHES = ["go", "javascript", "rust", "java"] // how their comments begin
const LANGUAGES: Record<string, string> = {
  py: "python",
  yaml: "yaml",
  yml: "yaml",
  toml: "toml",
  go: "go",
  js: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  ts: "javascript",
  mts: "javascript",
  rs: "rust",
  java: "java",
}
export const languageOf = (path: string) =>
  LANGUAGES[path.split(".").pop() ?? ""] ?? ""

const known = new Map<string, RegExp>()
function pattern(language: string) {
  let found = known.get(language)
  if (!found) {
    found = new RegExp(
      [
        SLASHES.includes(language)
          ? "(?<comment>//[^\\n]*|/\\*[^]*?(?:\\*/|(?![^])))"
          : "(?<comment>#[^\\n]*)",
        SLASHES.includes(language)
          ? "(?<string>`(?:\\\\.|[^`\\\\])*`?|\"(?:\\\\.|[^\"\\\\\\n])*\"?|'(?:\\\\.|[^'\\\\\\n])*'" +
            (language === "rust" ? ")" : "?)")
          : "(?<string>\"\"\"[^]*?(?:\"\"\"|(?![^]))|'''[^]*?(?:'''|(?![^]))|\"(?:\\\\.|[^\"\\\\\\n])*\"?|'(?:\\\\.|[^'\\\\\\n])*'?)",
        SLASHES.includes(language)
          ? "(?<name>(?<=\\b(?:func|function|class|fn|struct|interface|type|enum)\\s+)\\w+)"
          : language === "python"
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
