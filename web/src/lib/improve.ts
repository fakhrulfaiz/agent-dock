// Asks the coding agent again and again until the tests pass, with one yes of a person. Each round is a message in Ask, so everything it does is seen there.
// It lives on this page: when the page is closed, the round that runs still ends, and no other one begins.
import { get, messageOf, of, send } from "./api"
import type { Chat } from "./chat"
import type { FileChange } from "./edits"
import type { Trial, TrialResult, Where } from "./types"
import { Watched } from "./watched"

export const MOST_ROUNDS = 5
const PATIENCE = 2 // rounds without a gain, then it stops
const LONGEST = 1500 // characters of a reply in a request

export type Round = {
  passed: number
  of: number
  good: number // tries that passed, as a test can be sent several times
  words: string // what became of the change
  helped: boolean
}
type Kept = { before: number; now: number; of: number }
type Found = { changes: FileChange[]; clash: string | null }

class Stopped extends Error {}

const goodOf = (results: TrialResult[]) =>
  results.reduce((sum, r) => sum + r.good, 0)
const passedOf = (results: TrialResult[]) =>
  results.filter((r) => r.passed).length

/** What still fails, for the coding agent. */
function failing(results: TrialResult[]) {
  return results
    .filter((r) => !r.passed)
    .map((r) => {
      const why = [r.why, ...r.also].filter(Boolean).join("; ")
      const said = r.output.slice(0, LONGEST)
      return [
        `- The message: ${JSON.stringify(r.message)}`,
        r.before ? `  Said before it: ${JSON.stringify(r.before)}` : "",
        `  Why it does not pass: ${why}`,
        said && r.state !== "failed" ? `  The reply:\n<<<\n${said}\n>>>` : "",
      ]
        .filter(Boolean)
        .join("\n")
    })
    .join("\n\n")
}

/** With the answers that were kept. */
const PRACTICE =
  "Models and tools are not asked in these tests: they give the answers they gave in an earlier run. So another instruction to a model or another text of a tool shows no effect, " +
  "and asking a model or a tool more often than then fails. Repair the code around them. If that cannot make a test pass, say so and change nothing."

const RULES =
  "Find the reason in the code and repair it for every message of this kind. Do not write the words of these messages into the code. " +
  "If a test is wrong, or it needs another key, package or tool, change nothing and say so."

export class Improve extends Watched {
  open = false // whether a person looks at it
  running = false
  doing = "" // in a few words
  most = 3
  practice: boolean | null = null // the rounds ask no model of the agent; null: not chosen
  practiced = false // in the rounds that are shown
  rounds: Round[] = [] // the first one is how it was
  kept: Kept | null = null // tests that the coding agent never hears of
  ended = ""
  problem = ""
  private stopping = false
  private readonly id: string
  private readonly chat: Chat

  constructor(id: string, chat: Chat) {
    super()
    this.id = id
    this.chat = chat
  }

  show(open: boolean) {
    this.open = open
    this.changed()
  }

  choose(most: number) {
    this.most = most
    this.changed()
  }

  choosePractice(practice: boolean) {
    this.practice = practice
    this.changed()
  }

  /** To begin once more, with what was reached. */
  again() {
    Object.assign(this, { rounds: [], kept: null, ended: "" })
    this.changed()
  }

  async stop() {
    this.stopping = true
    this.say("Stopping")
    if (this.chat.busy) await this.chat.cancel()
    else await send("DELETE", of(this.id, "/trial"), {}).catch(() => {})
  }

  /** `more`: whether some tests are kept back. */
  async start(more: boolean, practiced: boolean) {
    if (this.running) return
    Object.assign(this, {
      running: true,
      stopping: false,
      rounds: [],
      kept: null,
      ended: "",
      problem: "",
      practiced,
    })
    try {
      this.ended = await this.work(more)
    } catch (error) {
      if (error instanceof Stopped) this.ended = "Stopped"
      else this.problem = messageOf(error)
      // What is left is what was tried and helped, not something in between.
      if (this.rounds.length) await this.back().catch(() => {})
    }
    Object.assign(this, { running: false, doing: "" })
    this.changed()
    this.chat.next(this.ended !== "Stopped")
  }

  private async work(more: boolean): Promise<string> {
    let changes = await this.changes()
    this.say("Running the tests")
    let best = await this.try(changes.length > 0)
    this.keep(best, "", false)
    if (best.every((r) => r.passed)) return "All of them pass already"
    await send("POST", of(this.id, "/ask/mark"), {})
    const rules = this.practiced ? `${RULES} ${PRACTICE}` : RULES
    let begin = `Some tests of this agent do not pass. ${rules}`
    let without = 0
    let why = `${this.most === 1 ? "The round is" : `All ${this.most} rounds are`} used`
    for (let round = 1; round <= this.most; round++) {
      this.say(`Round ${round} of ${this.most}`)
      await this.ask(`${begin}\n\n${failing(best)}`)
      const next = await this.changes()
      if (JSON.stringify(next) === JSON.stringify(changes)) {
        why = "The coding agent changed nothing. Read what it says"
        break
      }
      const loads = await send<{
        ok: boolean
        problem?: string
        where?: Where | null
      }>("POST", of(this.id, "/ask/check"), {})
      this.check()
      let results: TrialResult[] = []
      if (loads.ok) {
        this.say(`Round ${round} of ${this.most}: running the tests`)
        results = await this.try(true)
      }
      const helped =
        loads.ok &&
        (passedOf(results) - passedOf(best) || goodOf(results) - goodOf(best)) >
          0
      if (helped) {
        await send("POST", of(this.id, "/ask/mark"), {})
        ;[best, changes, without] = [results, next, 0]
        this.keep(results, "", true)
        if (results.every((r) => r.passed)) {
          why = "All of them pass"
          break
        }
        begin = `That helped: ${passedOf(best)} of ${best.length} tests pass now. These do not. ${rules}`
        continue
      }
      await this.back()
      without += 1
      this.keep(
        results,
        loads.ok ? "It did not help, so it was taken back" : "It did not load",
        false
      )
      if (without === PATIENCE) {
        why = `${PATIENCE} rounds without a gain`
        break
      }
      const { problem, where } = loads
      begin = `${
        loads.ok
          ? `With your last change ${passedOf(results)} of ${results.length} tests passed, which is no gain.`
          : `With your last change the agent does not load: ${problem}${where ? ` (${where.file}:${where.line})` : ""}.`
      } So it was taken back: the files are as they were before it. Try another way. These tests do not pass. ${rules}`
    }
    if (more && this.rounds.some((r) => r.helped)) {
      this.say("Running the tests that were kept back")
      this.kept = this.practiced
        ? await this.practiceKept()
        : await this.compareKept()
    }
    return why
  }

  private async compareKept(): Promise<Kept> {
    const { sides } = await this.trial({
      kept_back: true,
      sides: [{}, { changed: true }],
    })
    const [before, now] = sides!
    return { before: before.passed, now: now.passed, of: now.of }
  }

  private async practiceKept(): Promise<Kept> {
    const before = await this.trial({ kept_back: true })
    const now = await this.trial({ kept_back: true, changed: true })
    return {
      before: passedOf(before.results),
      now: passedOf(now.results),
      of: now.results.length,
    }
  }

  private say(words: string) {
    this.doing = words
    this.changed()
  }

  private check() {
    if (this.stopping) throw new Stopped()
  }

  private keep(results: TrialResult[], words: string, helped: boolean) {
    this.rounds = [
      ...this.rounds,
      {
        passed: passedOf(results),
        of: results.length,
        good: goodOf(results),
        words,
        helped,
      },
    ]
    this.changed()
  }

  private async changes() {
    const { changes, clash } = await get<Found>(of(this.id, "/ask/changes"))
    if (clash)
      throw new Error(
        `${clash} was changed in the agent meanwhile. Start over, so the coding agent sees it`
      )
    return changes
  }

  private back = () => send("POST", of(this.id, "/ask/back"), {})

  /** Sends it, and waits until the coding agent is done. A person answers what it asks. */
  private async ask(words: string) {
    this.check()
    const { chat } = this
    await this.until(() => !chat.loading && !chat.busy)
    const before = chat.last
    void chat.send(words)
    await this.until(
      () =>
        chat.last !== before &&
        !chat.busy &&
        !["running", "input_required"].includes(chat.last!.state)
    )
    this.check()
    const { state, problem } = chat.last!
    if (state === "cancelled") throw new Stopped()
    if (state === "failed") throw new Error(problem)
  }

  private until(there: () => boolean) {
    return new Promise<void>((done) => {
      const look = () => {
        if (!there()) return
        leave()
        done()
      }
      const leave = this.chat.subscribe(look)
      look()
    })
  }

  private try = async (changed: boolean) =>
    (await this.trial({ changed, kept_back: false })).results

  private async trial(what: object): Promise<Trial> {
    this.check()
    await send("POST", of(this.id, "/trial"), {
      tests: true,
      ...(this.practiced && { practice: true }),
      ...what,
    })
    for (;;) {
      await new Promise((next) => setTimeout(next, 1000))
      const { trial } = await get<{ trial: Trial | null }>(
        of(this.id, "/trial")
      )
      this.check()
      if (!trial) throw new Stopped()
      if (trial.running) continue
      const all = trial.sides?.flatMap((s) => s.results) ?? trial.results
      if (all.some((r) => r.state === "cancelled")) throw new Stopped()
      return trial
    }
  }
}
