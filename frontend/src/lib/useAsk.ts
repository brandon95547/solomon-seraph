/** A typed question: sent to the one assistant, its answer streamed into the transcript. */
import { useCallback, useRef, useState, type MutableRefObject } from 'react';
import { messagesFor, type HistoryEntry, type TypedTurn } from './history';
import type { OrbSignals } from './orbStates';
import { streamReply } from './reply';

type Options = {
  /** The transcript, for the turns the model is reminded of. */
  entries: HistoryEntry[];
  signals: MutableRefObject<OrbSignals>;
  /** Vision mode's camera frame, or null when it is off. */
  frame: () => string | null;
  onToolStart: (name: string) => void;
  /** The turn is over: the server's state and transcript are worth reading at once. */
  onSettled: () => void;
};

export function useAsk(options: Options) {
  const [turn, setTurn] = useState<TypedTurn | null>(null);
  const [error, setError] = useState('');
  const abortRef = useRef<AbortController | null>(null);
  const latest = useRef(options);
  latest.current = options;

  const stop = useCallback(() => abortRef.current?.abort(), []);

  /** Resolves false when the question never reached Solomon, so it can be put back in the box. */
  const ask = useCallback(async (text: string): Promise<boolean> => {
    abortRef.current?.abort();
    const abort = new AbortController();
    abortRef.current = abort;
    const { entries, signals, frame } = latest.current;
    const orb = signals.current;
    orb.effort = 'easy';
    orb.tools = 0;
    setError('');
    // A second of slack: the server may stamp the question a moment before this clock does.
    const since = Date.now() / 1000 - 1;
    setTurn({ since, user: text, reply: '', done: false });

    let shown = '';
    let failed = '';
    try {
      await streamReply({
        messages: messagesFor(entries, text),
        image: frame() || undefined,
        signal: abort.signal,
        onText: (full) => {
          shown = full;
          setTurn((t) => (t?.since === since ? { ...t, reply: full } : t));
        },
        onEvent: (ev) => {
          if (ev.type === 'effort') orb.effort = ev.level;
          else if (ev.type === 'tool') {
            orb.tools = Math.max(0, orb.tools + (ev.phase === 'start' ? 1 : -1));
            if (ev.phase === 'start') latest.current.onToolStart(ev.name);
          } else if (ev.type === 'error') orb.errorAt = performance.now();
        },
      });
    } catch (e) {
      if (!abort.signal.aborted) failed = (e as Error).message;
    }
    if (abortRef.current !== abort) return true; // a newer question took over
    abortRef.current = null;
    orb.tools = 0;
    orb.effort = 'easy';
    if (failed) {
      orb.errorAt = performance.now();
      setError(`I couldn't reach Solomon (${failed}).`);
    } else if (!shown && !abort.signal.aborted) {
      setError('Solomon gave no answer.');
    } else if (shown) {
      orb.doneAt = performance.now();
    }
    setTurn((t) => (t?.since !== since ? t : shown ? { ...t, done: true } : null));
    latest.current.onSettled();
    return !failed;
  }, []);

  return { turn, error, busy: !!turn && !turn.done, ask, stop };
}
