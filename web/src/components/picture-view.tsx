import { useEffect, useState } from "react"

import { Problem, Quiet } from "@/components/form"
import { messageOf, picturePath, request } from "@/lib/api"
import { cn } from "@/lib/utils"

/** A picture of an agent's folder. It fits the space; a press shows it in its own size. */
export function PictureView(props: {
  id: string
  path: string
  version: string
}) {
  const { id, path, version } = props
  const [shown, setShown] = useState<{ url: string; bytes: number } | null>(
    null
  )
  const [size, setSize] = useState("")
  const [large, setLarge] = useState(false)
  const [problem, setProblem] = useState("")
  useEffect(() => {
    let url = ""
    let gone = false
    request(picturePath(id, path))
      .then((response) => response.blob())
      .then((blob) => {
        if (gone) return
        url = URL.createObjectURL(blob)
        setShown({ url, bytes: blob.size })
        setProblem("")
      })
      .catch((error) => !gone && setProblem(messageOf(error)))
    return () => {
      gone = true
      URL.revokeObjectURL(url)
    }
  }, [id, path, version])
  if (problem)
    return (
      <div className="p-4">
        <Problem>{problem}</Problem>
      </div>
    )
  if (!shown) return <Quiet>Loading…</Quiet>
  return (
    <div className="relative min-h-0 flex-1 bg-well">
      <div className="flex h-full overflow-auto p-6">
        <button
          type="button"
          title={large ? "Fit" : "Own size"}
          className={cn(
            "m-auto rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring",
            large
              ? "cursor-zoom-out"
              : "flex max-h-full max-w-full cursor-zoom-in"
          )}
          onClick={() => setLarge(!large)}
        >
          <img
            src={shown.url}
            alt={path}
            className={cn(
              "rounded-md",
              large ? "max-w-none" : "max-h-full max-w-full object-contain",
              // One without a size of its own would shrink to nothing.
              /\.svg$/i.test(path) && (large ? "w-200" : "w-80")
            )}
            onLoad={(e) => {
              const { naturalWidth: w, naturalHeight: h } = e.currentTarget
              setSize(w && h ? `${w} × ${h}, ` : "")
            }}
            onError={() => setProblem("This picture is broken")}
          />
        </button>
      </div>
      <p className="absolute right-3 bottom-2 rounded bg-board px-2 py-0.5 text-xs text-muted-foreground tabular-nums">
        {size}
        {sizeOf(shown.bytes)}
      </p>
    </div>
  )
}

const sizeOf = (bytes: number) =>
  bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`
