import { useState, type FormEvent } from 'react';
import { Send, Square } from 'lucide-react';
import './AskBar.css';

/** The box to type a request in. The answer streams into the transcript as text. */
export function AskBar({
  busy,
  error,
  onAsk,
  onStop,
}: {
  busy: boolean;
  error: string;
  /** Resolves false when the request never reached Solomon. */
  onAsk: (text: string) => Promise<boolean>;
  onStop: () => void;
}) {
  const [draft, setDraft] = useState('');
  const send = (e: FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setDraft('');
    // Not sent: put it back, unless something new was typed meanwhile.
    void onAsk(text).then((sent) => sent || setDraft((d) => d || text));
  };
  return (
    <div className="jv-ask">
      <p className="jv-ask-note" role="alert">{error}</p>
      <form className="jv-bar" onSubmit={send}>
        <label className="sr-only" htmlFor="jv-input">Message Solomon</label>
        <input id="jv-input" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Type a command…" autoComplete="off" />
        {busy ? (
          <button type="button" className="jv-icon" onClick={onStop} aria-label="Stop the answer">
            <Square size={18} />
          </button>
        ) : (
          <button type="submit" className="jv-icon" aria-label="Send" disabled={!draft.trim()}>
            <Send size={18} />
          </button>
        )}
      </form>
    </div>
  );
}
