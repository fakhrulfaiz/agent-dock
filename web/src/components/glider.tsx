import { useLayoutEffect, useRef } from "react"

import { cn } from "@/lib/utils"

/** The mark of the open tab or row. It moves from the last one to the next. Put it first in a `relative` box. */
export function Glider({ to, className }: { to: string; className?: string }) {
  const mark = useRef<HTMLSpanElement>(null)
  const last = useRef<string>(undefined)
  useLayoutEffect(() => {
    const me = mark.current!
    const box = me.parentElement!
    const place = (moves: boolean) => {
      const on = box.querySelector<HTMLElement>('[aria-current="page"]')
      me.style.opacity = on && on.offsetHeight ? "1" : "0"
      if (!on) return
      const a = box.getBoundingClientRect()
      const b = on.getBoundingClientRect()
      me.style.transitionProperty = moves ? "" : "none"
      me.style.transform = `translate(${b.left - a.left + box.scrollLeft - box.clientLeft}px, ${b.top - a.top + box.scrollTop - box.clientTop}px)`
      me.style.width = `${b.width}px`
      me.style.height = `${b.height}px`
    }
    place(last.current !== undefined && last.current !== "" && to !== "")
    last.current = to
    let first = true
    const watch = new ResizeObserver(() => {
      if (!first) place(false)
      first = false
    })
    watch.observe(box)
    const on = box.querySelector<HTMLElement>('[aria-current="page"]')
    if (on) watch.observe(on)
    return () => watch.disconnect()
  }, [to])
  return (
    <span
      ref={mark}
      aria-hidden
      className={cn(
        "pointer-events-none absolute top-0 left-0 transition-[transform,width,height] duration-250 ease-out-expo motion-reduce:transition-none",
        className
      )}
    />
  )
}
