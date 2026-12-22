// A file of an agent as it is edited here.
import { filePath, get } from "./api"

export type Draft = {
  text: string
  saved: string
  version: string
  windows: boolean
}

/** The editor knows only \n. A file whose lines all end the Windows way is saved that way again. */
export async function loadFile(id: string, path: string): Promise<Draft> {
  const { text, version } = await get<{ text: string; version: string }>(
    filePath(id, path)
  )
  const plain = text.replaceAll("\r\n", "\n")
  const windows = plain !== text && !/(?<!\r)\n/.test(text)
  return { text: plain, saved: plain, version, windows }
}
