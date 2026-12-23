import { afterEach, describe, expect, it, vi } from 'vitest';
import { plainReply, streamReply } from './reply';

const fetchMock = vi.fn<typeof fetch>();

/** A response whose body arrives in the given pieces. */
function streamed(pieces: string[]): Response {
  const enc = new TextEncoder();
  return new Response(
    new ReadableStream({
      start(c) {
        pieces.forEach((p) => c.enqueue(enc.encode(p)));
        c.close();
      },
    }),
  );
}

afterEach(() => fetchMock.mockReset());

describe('plainReply', () => {
  it('drops the reasoning block and markdown marks', () => {
    expect(plainReply('<think>hmm</think>**Done.** See [the page](http://x).')).toBe('Done. See the page.');
  });
});

describe('streamReply', () => {
  it('asks the desktop conversation for a typed, unspoken answer', async () => {
    globalThis.fetch = fetchMock.mockResolvedValue(streamed(['Hi.']));
    const messages = [{ role: 'user', content: 'hello' }];

    await streamReply({ messages, onText: () => undefined, onEvent: () => undefined });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/v1/solomon/reply/stream');
    expect(JSON.parse(String(init?.body))).toEqual({ conversation_id: 'desktop', messages, events: true, spoken: false });
  });

  it('separates the answer from status frames split across chunks', async () => {
    globalThis.fetch = fetchMock.mockResolvedValue(
      streamed(['Opening ', '\x1e{"type":"tool","name":"open_app",', '"phase":"start"}\n', 'Notes.']),
    );
    const seen: string[] = [];
    const events: unknown[] = [];

    const full = await streamReply({ messages: [], onText: (t) => seen.push(t), onEvent: (e) => events.push(e) });
    expect(full).toBe('Opening Notes.');
    expect(seen).toEqual(['Opening', 'Opening Notes.']);
    expect(events).toEqual([{ type: 'tool', name: 'open_app', phase: 'start' }]);
  });

  it('rejects when the server refuses', async () => {
    globalThis.fetch = fetchMock.mockResolvedValue(new Response('no', { status: 503 }));
    await expect(streamReply({ messages: [], onText: () => undefined, onEvent: () => undefined })).rejects.toThrow('error 503');
  });
});
