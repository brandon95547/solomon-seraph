import { useEffect, useRef } from 'react';
import type { Line } from '../lib/history';
import { Panel } from './Panel';
import './Transcript.css';

/** Everything said to Solomon and what it answered, spoken or typed, newest last. */
export function Transcript({ lines }: { lines: Line[] }) {
  const bodyRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    bodyRef.current?.scrollTo({ top: bodyRef.current.scrollHeight });
  }, [lines]);

  const last = [...lines].reverse().find((l) => l.text)?.text;
  return (
    <Panel id="log" title="Transcript" label="Transcript" summary={<span className="jv-sum">{last ?? 'No messages yet'}</span>}>
      <div ref={bodyRef} className="jv-log-body" aria-live="polite">
        {!lines.length && <p className="jv-hint">Say “Solomon” and what you need, or type it below.</p>}
        {lines.map((l, i) => (
          <p key={i} className={`jv-line jv-${l.role}`}>
            <b>{l.role === 'user' ? 'You' : 'Solomon'}</b>
            {l.text || <span className="jv-dots" aria-label="thinking">···</span>}
          </p>
        ))}
      </div>
    </Panel>
  );
}
