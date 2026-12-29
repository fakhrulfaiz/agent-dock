import { DownloadIcon, EyeIcon, FileTextIcon, XIcon } from "lucide-react"
import { useEffect, useState } from "react"

import { Button } from "@/components/ui/button"
import { messageOf } from "@/lib/api"
import { download, isPicture, isText, load, sizeOf } from "@/lib/attachments"
import type { RunFile } from "@/lib/types"
import { cn } from "@/lib/utils"

/** An address for a file that this page holds, for as long as it is shown. */
function useAddress(blob: Blob | null) {
  const [address, setAddress] = useState("")
  useEffect(() => {
    if (!blob) return
    const made = URL.createObjectURL(blob)
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the address has to be given back when it is not shown any more
    setAddress(made)
    return () => URL.revokeObjectURL(made)
  }, [blob])
  return address
}

const chip =
  "flex min-w-0 max-w-full items-center gap-2 rounded-lg bg-well p-1.5 text-xs text-foreground"

/** What will be sent, each with a cross to take it away. */
export function Attached(props: {
  files: File[]
  onRemove?: (at: number) => void
}) {
  const { onRemove } = props
  if (!props.files.length) return null
  return (
    <ul
      aria-label={onRemove ? "Files to send" : "Files"}
      className={
        onRemove
          ? "flex w-full flex-wrap gap-2 px-3 pt-3"
          : "flex max-w-full flex-wrap justify-end gap-2"
      }
    >
      {props.files.map((file, at) => (
        <Waiting
          key={`${file.name} ${file.lastModified} ${at}`}
          file={file}
          onRemove={onRemove && (() => onRemove(at))}
        />
      ))}
    </ul>
  )
}

function Waiting({ file, onRemove }: { file: File; onRemove?: () => void }) {
  const address = useAddress(isPicture(file.type) ? file : null)
  return (
    <li className={chip}>
      {address ? (
        <img src={address} alt="" className="size-8 rounded object-cover" />
      ) : (
        <FileTextIcon className="size-4 shrink-0 text-muted-foreground" />
      )}
      <span className="min-w-0 truncate" title={file.name}>
        {file.name}
      </span>
      <span className="shrink-0 text-muted-foreground">
        {sizeOf(file.size)}
      </span>
      {onRemove && (
        <Button
          type="button"
          variant="ghost"
          size="icon-xs"
          aria-label={`Remove ${file.name}`}
          title="Remove"
          onClick={onRemove}
        >
          <XIcon />
        </Button>
      )}
    </li>
  )
}

/** Files that the code wrote in its folder. Only the owner sees them. */
export function Written(props: { agent: string; files: RunFile[] }) {
  if (!props.files.length) return null
  return (
    <section className="grid grid-cols-[minmax(0,1fr)] gap-1.5">
      <h3
        className="text-xs text-muted-foreground"
        title="Its code wrote them in its folder. Apps and shared chats do not get them"
      >
        Files it wrote, only for you
      </h3>
      <Files {...props} />
    </section>
  )
}

const READABLE = 200 * 1024

/** Files of a message or a reply: pictures are shown, all can be downloaded. */
export function Files(props: {
  agent: string
  files: RunFile[]
  end?: boolean // on the side of the person
}) {
  const { agent, files, end } = props
  if (!files.length) return null
  return (
    <ul className={cn("flex max-w-full flex-wrap gap-2", end && "justify-end")}>
      {files.map((file) => (
        <li key={file.id} className="max-w-full min-w-0">
          <Given agent={agent} file={file} />
        </li>
      ))}
    </ul>
  )
}

function Given({ agent, file }: { agent: string; file: RunFile }) {
  const [blob, setBlob] = useState<Blob | null>(null)
  const [problem, setProblem] = useState("")
  const [text, setText] = useState<string | null>(null)
  const address = useAddress(blob)
  const { run, id, type } = file
  const shown = isPicture(type)
  const readable = isText(type) && file.size <= READABLE
  useEffect(() => {
    if (!shown) return
    let current = true
    load(agent, { run, id, type }).then(
      (found) => current && setBlob(found),
      (error) => current && setProblem(messageOf(error))
    )
    return () => {
      current = false
    }
  }, [agent, run, id, type, shown])
  return (
    <figure className="grid max-w-full gap-1.5">
      {shown && !problem && (
        <div className="flex min-h-24 min-w-24 items-center overflow-hidden rounded-lg bg-well">
          {address && (
            <img
              src={address}
              alt={file.name}
              className="max-h-80 max-w-full object-contain"
            />
          )}
        </div>
      )}
      <figcaption className={cn(chip, "w-fit")}>
        <FileTextIcon className="size-4 shrink-0 text-muted-foreground" />
        <span className="min-w-0 truncate" title={file.name}>
          {file.name}
        </span>
        <span className="shrink-0 text-muted-foreground">
          {problem || sizeOf(file.size)}
        </span>
        {!problem && readable && (
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label={`Show ${file.name}`}
            aria-expanded={text !== null}
            title={text === null ? "Show" : "Hide"}
            onClick={() =>
              text === null
                ? void load(agent, file)
                    .then((found) => found.text())
                    .then(setText)
                    .catch((error) => setProblem(messageOf(error)))
                : setText(null)
            }
          >
            <EyeIcon />
          </Button>
        )}
        {!problem && (
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            aria-label={`Download ${file.name}`}
            title="Download"
            onClick={() =>
              download(agent, file).catch((error) =>
                setProblem(messageOf(error))
              )
            }
          >
            <DownloadIcon />
          </Button>
        )}
      </figcaption>
      {text !== null && (
        <pre className="max-h-72 overflow-auto rounded-lg bg-well p-3 text-xs wrap-anywhere whitespace-pre-wrap">
          {text}
        </pre>
      )}
    </figure>
  )
}
