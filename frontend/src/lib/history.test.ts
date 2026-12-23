import { describe, expect, it } from 'vitest';
import { messagesFor, transcriptLines, type HistoryEntry } from './history';

const entry = (ts: number, role: HistoryEntry['role'], text: string): HistoryEntry => ({ id: `e${ts}`, ts, role, text });
const past = [entry(10, 'user', 'open Notes'), entry(11, 'solomon', 'Notes is open.')];

describe('messagesFor', () => {
  it('sends the last turns, then the typed question, with no system prompt', () => {
    expect(messagesFor(past, 'close it')).toEqual([
      { role: 'user', content: 'open Notes' },
      { role: 'assistant', content: 'Notes is open.' },
      { role: 'user', content: 'close it' },
    ]);
  });

  it('keeps only the newest twelve lines', () => {
    const many = Array.from({ length: 30 }, (_, i) => entry(i, i % 2 ? 'solomon' : 'user', `line ${i}`));
    const sent = messagesFor(many, 'next');
    expect(sent).toHaveLength(13);
    expect(sent[0].content).toBe('line 18');
  });
});

describe('transcriptLines', () => {
  it('shows the transcript as it is when nothing was typed', () => {
    expect(transcriptLines(past, null)).toBe(past);
  });

  it('shows a typed turn while its answer streams, without the server copy of the question', () => {
    const turn = { since: 20, user: 'what time is it', reply: 'It is', done: false };
    const lines = transcriptLines([...past, entry(20.5, 'user', 'what time is it')], turn);
    expect(lines.map((l) => l.text)).toEqual(['open Notes', 'Notes is open.', 'what time is it', 'It is']);
  });

  it('hands over to the transcript once the server has written the answer', () => {
    const turn = { since: 20, user: 'what time is it', reply: 'It is noon.', done: true };
    const written = [...past, entry(20.5, 'user', 'what time is it'), entry(22, 'solomon', 'It is noon.')];
    expect(transcriptLines(written, turn)).toBe(written);
  });

  it('keeps a finished turn on screen until the transcript catches up', () => {
    const turn = { since: 20, user: 'what time is it', reply: 'It is noon.', done: true };
    expect(transcriptLines(past, turn)).toHaveLength(4);
  });
});
