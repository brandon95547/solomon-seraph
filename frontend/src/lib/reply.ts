/** A typed question to the one assistant (/v1/solomon/reply/stream), answered as text. */
import { postJson } from './api';
import { splitStatusFrames, type OrbEvent } from './orbStates';

// The desktop app's conversation: typed and spoken turns are one exchange.
const CONVERSATION = 'desktop';

/** The answer as plain text: no reasoning block, no markdown marks. */
export function plainReply(text: string): string {
  return text
    .replace(/<think>[\s\S]*?(<\/think>|$)/g, '')
    .replace(/[*_#`>~]/g, '')
    .replace(/\[(.*?)\]\(.*?\)/g, '$1')
    .replace(/\s+/g, ' ')
    .trim();
}

/**
 * Stream the answer. `onText` gets the whole answer so far each time more arrives;
 * `onEvent` gets the status frames (effort, tool use) mixed into the stream.
 * Resolves with the finished answer; rejects when the server refuses or the stream breaks.
 */
export async function streamReply(o: {
  messages: { role: string; content: string }[];
  /** Vision mode: what the camera sees now, as a JPEG data URL. */
  image?: string;
  signal?: AbortSignal;
  onText: (full: string) => void;
  onEvent: (ev: OrbEvent) => void;
}): Promise<string> {
  const r = await postJson(
    '/v1/solomon/reply/stream',
    // spoken: false, because this was typed: the answer is shown here, never spoken
    { conversation_id: CONVERSATION, messages: o.messages, events: true, spoken: false, image: o.image },
    { signal: o.signal },
  );
  if (!r.ok || !r.body) throw new Error(`error ${r.status}`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let raw = '';
  let partial = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    const { text, events, rest } = splitStatusFrames(partial + dec.decode(value, { stream: true }));
    partial = rest;
    events.forEach(o.onEvent);
    if (text) {
      raw += text;
      o.onText(plainReply(raw));
    }
  }
  return plainReply(raw);
}
