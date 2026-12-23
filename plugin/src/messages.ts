/** What of a DSH request goes to the agent: the caller's own words, never Agentry's prompt, tools or notes. */

import type { ImageBlock, RequestMessage } from '@deepseek-ai/dsh-llm'

/** Flag of the blocks the Agentry API adds for its own model (`NOTE_FLAG` there). */
const NOTE_FLAG = 'agentryNote'
/** User-role messages a person or another agent wrote. Everything else is context the harness added. */
const CALLER_KINDS = new Set(['user', 'schedule', 'agent-message'])
export const HISTORY_LIMIT = 20_000

export interface Sent {
  id: string
  text: string
}

export type Picture = ImageBlock['attachment']

/** The pictures in a message. Agentry leaves some out of long conversations and puts words in their place. */
function picturesOf(message: RequestMessage): Picture[] {
  return message.content.flatMap(block => block.type === 'image' && block.offloaded !== true ? [block.attachment] : [])
}

function textOf(message: RequestMessage): string {
  return message.content
    .flatMap(block => block.type === 'text' && (block as unknown as Record<string, unknown>)[NOTE_FLAG] !== true ? [block.text] : [])
    .join('\n\n')
}

function fromCaller(message: RequestMessage): boolean {
  return message.role === 'user' && message.source !== undefined && CALLER_KINDS.has(message.source.kind)
}

/**
 * A reply that finished. A stopped turn leaves its partial text as an assistant message; only a finished dock
 * reply carries the replay state the adapter puts on its `finish` chunk.
 */
function isCompletedReply(message: RequestMessage, provider: string): boolean {
  if (message.role !== 'assistant' || !('source' in message)) return false
  return message.source.provider !== provider || message.source.replayState !== undefined
}

/**
 * The user messages since the last completed reply, their pictures, and the earlier turns as plain text (for a service
 * that does not know the conversation).
 */
export function outgoing(messages: readonly RequestMessage[], provider: string): { messages: Sent[]; pictures: Picture[]; history: string } {
  let start = 0
  messages.forEach((message, index) => {
    if (isCompletedReply(message, provider)) start = index + 1
  })
  const fresh = messages.slice(start).filter(fromCaller)
    .map(message => ({ id: String(message.id), text: textOf(message), pictures: picturesOf(message) }))
    .filter(message => message.text.trim() !== '' || message.pictures.length > 0)
  const history = messages.slice(0, start).flatMap((message) => {
    const speaker = message.role === 'assistant' ? 'Assistant' : fromCaller(message) ? 'User' : undefined
    const text = speaker === undefined ? '' : textOf(message)
    return text.trim() === '' ? [] : [`${speaker}: ${text}`]
  }).join('\n\n')
  return { messages: fresh.map(({ id, text }) => ({ id, text })), pictures: fresh.flatMap(message => message.pictures), history: history.slice(-HISTORY_LIMIT) }
}

/**
 * A title from the first words of the first message. DSH's title request is one user message: a line of
 * instruction, then a JSON array of `{seq, text}`.
 */
export function titleFrom(messages: readonly RequestMessage[]): string {
  const input = messages.map(textOf).join('\n')
  const rows = JSON.parse(input.slice(input.indexOf('\n') + 1)) as Array<{ text?: unknown }>
  const words = String(rows[0]?.text ?? '').trim().split(/\s+/u).slice(0, 6).join(' ')
  if (words === '') throw new Error('no words for a title')
  return words.length > 60 ? `${words.slice(0, 59)}…` : words
}
