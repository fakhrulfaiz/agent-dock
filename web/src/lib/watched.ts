import { useSyncExternalStore } from "react"

/** Something that changes outside React; every component that uses it is drawn again after `changed()`. */
export class Watched {
  private version = 0
  private readonly listeners = new Set<() => void>()

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }
  readonly snapshot = () => this.version

  changed() {
    this.version += 1
    for (const listener of this.listeners) listener()
  }
}

export function useWatched<T extends Watched>(it: T): T {
  useSyncExternalStore(it.subscribe, it.snapshot)
  return it
}
