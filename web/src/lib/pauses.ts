// The steps at which runs wait, as a person set them on the graph. They stay as long as the page is open, also after a reload.
type When = "before" | "after"
const KEY = "agent-dock-pauses-"

export const pauses = {
  of(agent: string): Record<When, string[]> {
    try {
      const kept = JSON.parse(sessionStorage.getItem(KEY + agent) ?? "{}")
      return { before: kept.before ?? [], after: kept.after ?? [] }
    } catch {
      return { before: [], after: [] }
    }
  },
  toggle(agent: string, when: When, step: string) {
    const now = this.of(agent)
    now[when] = now[when].includes(step)
      ? now[when].filter((one) => one !== step)
      : [...now[when], step]
    try {
      sessionStorage.setItem(KEY + agent, JSON.stringify(now))
    } catch {
      // Without storage nothing can be set.
    }
  },
  /** As a message carries it. */
  sent(agent: string) {
    const now = this.of(agent)
    return now.before.length + now.after.length ? { pause: now } : {}
  },
}
