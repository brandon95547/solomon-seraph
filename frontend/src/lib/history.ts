/**
 * The transcript the Solomon server keeps (/v1/solomon/history). The server
 * writes every turn, spoken or typed; the HUD only reads it.
 */
import { getJson } from './api';

export type HistoryEntry = { id: string; ts: number; role: 'user' | 'solomon'; text: string };
export type Line = { role: 'user' | 'solomon'; text: string };

/** A typed question and its answer as it streams in, until the server's transcript has them. */
export type TypedTurn = { since: number; user: string; reply: string; done: boolean };

const CONTEXT_TURNS = 12;

export async function fetchHistory(limit = 30): Promise<HistoryEntry[]> {
  return (await getJson<{ entries: HistoryEntry[] }>(`/v1/solomon/history?limit=${limit}`))?.entries ?? [];
}

/** What the model is sent with a typed question: the last turns, then the question. */
export function messagesFor(entries: HistoryEntry[], text: string): { role: string; content: string }[] {
  return [
    ...entries.slice(-CONTEXT_TURNS).map((e) => ({ role: e.role === 'solomon' ? 'assistant' : 'user', content: e.text })),
    { role: 'user', content: text },
  ];
}

/**
 * The lines to show. A typed turn is shown from the page until the server's
 * transcript holds an answer written after it; then the transcript alone is shown,
 * so no line appears twice.
 */
export function transcriptLines(entries: HistoryEntry[], turn: TypedTurn | null): Line[] {
  if (!turn) return entries;
  if (turn.done && entries.some((e) => e.role === 'solomon' && e.ts >= turn.since)) return entries;
  return [
    ...entries.filter((e) => e.ts < turn.since),
    { role: 'user', text: turn.user },
    { role: 'solomon', text: turn.reply },
  ];
}
