// Files that go with a message, and those that agents give back.
import { of, request } from "./api"
import type { Agent, RunFile } from "./types"

const MB = 1024 * 1024
export const MOST = 10

/** Pictures that are shown. The service has looked at their first bytes. */
export const isPicture = (type: string) =>
  ["image/png", "image/jpeg", "image/gif", "image/webp"].includes(type)

/** Those that can be read here. HTML and SVG show as their text, and never run. */
export const isText = (type: string) =>
  type.startsWith("text/") ||
  /^(application\/(json|yaml|xml|toml|x-yaml)|image\/svg\+xml)$/.test(type)

export const sizeOf = (bytes: number) =>
  bytes < 1024
    ? `${bytes} bytes`
    : bytes < MB
      ? `${Math.round(bytes / 1024)} KB`
      : `${(bytes / MB).toFixed(1)} MB`

const fits = (type: string, wanted: string[]) =>
  wanted.some((one) => {
    const [kind, rest] = one.split("/")
    const [mine, more] = type.split("/")
    return (kind === "*" || kind === mine) && (rest === "*" || rest === more)
  })

/** Whether the agent takes files at all. One with a form only takes those that agent.yaml names. */
export const takesFiles = ({ files }: Agent) =>
  !!files && (files.any || files.text || files.types.length > 0)

/** Why these cannot be sent, as far as that can be told here. The service looks closer. */
export function wrongWith(
  agent: Pick<Agent, "name" | "files">,
  files: File[],
  largest: number
) {
  const { files: offer, name } = agent
  if (!offer) return ""
  if (files.length > MOST) return `A message can have at most ${MOST} files`
  let total = 0
  for (const file of files) {
    total += file.size
    if (file.size > largest)
      return `${file.name} is too large. A file can have at most ${sizeOf(largest)}`
    if (offer.any || fits(file.type, offer.types)) continue
    if (!offer.text) return `${name} takes only ${offer.types.join(", ")}`
    if (/^(image\/(?!svg)|audio\/|video\/|application\/pdf)/.test(file.type))
      return `${name} cannot take ${file.name}. ${
        /^(image|application)/.test(file.type)
          ? "Pictures and PDF can be turned on in its settings, under Files"
          : "It takes text files"
      }`
  }
  return total > 2 * largest
    ? `The files are too large together. A message can have at most ${sizeOf(2 * largest)}`
    : ""
}

export const inBase64 = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(",")[1] ?? "")
    reader.onerror = () => reject(new Error(`${file.name} could not be read`))
    reader.readAsDataURL(file)
  })

type Which = Pick<RunFile, "run" | "id" | "type">

export async function load(agent: string, file: Which): Promise<Blob> {
  const response = await request(
    of(agent, `/attachments/${file.run}/${file.id}`)
  )
  return new Blob([await response.arrayBuffer()], { type: file.type })
}

export async function download(agent: string, file: RunFile) {
  const url = URL.createObjectURL(await load(agent, file))
  const link = document.createElement("a")
  link.href = url
  link.download = file.name.split("/").at(-1)!
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
}

/** The same files once more, for sending a message again. */
export const again = (agent: string, files: RunFile[]) =>
  Promise.all(
    files.map(
      async (f) => new File([await load(agent, f)], f.name, { type: f.type })
    )
  )
