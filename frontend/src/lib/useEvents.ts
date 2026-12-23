/**
 * What the server and the desktop app report (/v1/solomon/events): the assistant's
 * voice state, when the transcript last changed, Pilot, and requests to open the
 * voice setup or Vision mode. This is the HUD's only poll of them.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { getJson } from './api';

const POLL_MS = 2000;
/** Polls in a row with no answer before Solomon's own window closes itself: Solomon has quit. */
const GONE_AFTER = 3;
/** After a restart was announced the server is away for a while: the window waits this long. */
const RESTART_MS = 120_000;
const IS_APP_WINDOW = new URLSearchParams(window.location.search).get('app') === '1';

type Events = {
  state: string;
  history_at: number;
  voice_setup_at: number;
  vision_at: number;
  vision_on: boolean;
  pilot_on: boolean;
  pilot_status: string;
  pilot_since: number;
  pilot_took: number;
  restart_at: number;
};

export type Live = {
  /** idle, hearing, thinking, speaking, paused, error, starting; offline when the server is down. */
  state: string;
  /** When the transcript's newest line was written (unix s), 0 if there is none. */
  historyAt: number;
  /** Pilot's status line, '' while Pilot is off. */
  pilot: string;
  /** Pilot is driving the Mac right now. */
  pilotRunning: boolean;
};

const START: Live = { state: 'starting', historyAt: 0, pilot: '', pilotRunning: false };

export function useEvents(on: { voiceSetup: () => void; vision: (on: boolean) => void }): Live & { poll: () => void } {
  const [live, setLive] = useState(START);
  const handlers = useRef(on);
  handlers.current = on;
  // The newest request already acted on; -1 until the first answer, so an old one isn't replayed.
  const seen = useRef({ voiceSetup: -1, vision: -1 });
  const away = useRef({ misses: 0, restartSeen: 0 });

  const poll = useCallback(() => {
    void getJson<Events>('/v1/solomon/events').then((d) => {
      // The same answer keeps the same object, so the page isn't drawn again every poll.
      setLive((was) => {
        const next: Live = d
          ? {
              state: d.state,
              historyAt: d.history_at,
              pilot: d.pilot_on ? d.pilot_status || 'ready' : '',
              pilotRunning: d.pilot_on && d.pilot_since > 0 && !d.pilot_took,
            }
          : { ...was, state: 'offline', pilotRunning: false };
        return (Object.keys(next) as (keyof Live)[]).every((k) => was[k] === next[k]) ? was : next;
      });
      const gone = away.current;
      if (!d) {
        // Quit takes the window along: left open, it showed a dead page, and the
        // next start opened another one beside it.
        gone.misses += 1;
        const restarting = Date.now() - gone.restartSeen < RESTART_MS;
        if (IS_APP_WINDOW && gone.misses >= GONE_AFTER && !restarting) window.close();
        return;
      }
      gone.misses = 0;
      if (d.restart_at * 1000 > Date.now() - RESTART_MS) gone.restartSeen = Date.now();
      const s = seen.current;
      // "learn my voice", said to the desktop app: open the voice setup here
      if (s.voiceSetup >= 0 && d.voice_setup_at > s.voiceSetup) handlers.current.voiceSetup();
      s.voiceSetup = d.voice_setup_at ?? 0;
      // "vision mode" / "exit vision mode"
      if (s.vision >= 0 && d.vision_at > s.vision) handlers.current.vision(!!d.vision_on);
      s.vision = d.vision_at ?? 0;
    });
  }, []);

  useEffect(() => {
    poll(); // at once, so the state shows on open
    const id = setInterval(poll, POLL_MS);
    return () => clearInterval(id);
  }, [poll]);

  return { ...live, poll };
}
