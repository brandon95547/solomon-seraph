import { useEffect, useRef, useState } from 'react';
import { Check, Mic, Square } from 'lucide-react';
import { apiFetch, getJson, postJson } from '../lib/api';
import './VoiceSetup.css';

/** Voice ID setup: the owner reads three lines, and Solomon then answers only that voice. */
const MAX_MS = 10000;
/** How often the open setup tells the server it is open (the server forgets after 10 s). */
const OPEN_BEAT_MS = 4000;

type Clip = { blob: Blob; secs: number };
type Voice = { lines: string[]; enrolled: boolean } | null;

export function VoiceSetup({ onClose }: { onClose: () => void }) {
  const [voice, setVoice] = useState<Voice>(null);
  useEffect(() => {
    void getJson<NonNullable<Voice>>('/v1/solomon/voice').then((d) => d && setVoice(d));
  }, []);
  // The lines start with "Solomon": the desktop app stops listening while this is open.
  useEffect(() => {
    const tell = (open: boolean) => void postJson('/v1/solomon/voice/setup', { open }).catch(() => undefined);
    tell(true);
    const id = setInterval(() => tell(true), OPEN_BEAT_MS);
    return () => {
      clearInterval(id);
      tell(false);
    };
  }, []);
  const lines = voice?.lines ?? [];
  const enrolled = !!voice?.enrolled;
  const setEnrolled = (e: boolean) => setVoice({ lines, enrolled: e });
  const [clips, setClips] = useState<(Clip | null)[]>([null, null, null]);
  const [rec, setRec] = useState<number | null>(null); // line being recorded
  const [secs, setSecs] = useState(0);
  const [status, setStatus] = useState('');
  const recRef = useRef<{ r: MediaRecorder; stream: MediaStream; t0: number; timer: number } | null>(null);

  useEffect(() => () => recRef.current?.stream.getTracks().forEach((t) => t.stop()), []);

  const stop = () => recRef.current?.r.state === 'recording' && recRef.current.r.stop();

  const record = async (i: number) => {
    if (rec !== null) return stop();
    setStatus('');
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const r = new MediaRecorder(stream);
      const parts: Blob[] = [];
      r.ondataavailable = (e) => e.data.size && parts.push(e.data);
      const t0 = performance.now();
      r.onstop = () => {
        clearInterval(recRef.current?.timer);
        stream.getTracks().forEach((t) => t.stop());
        const s = (performance.now() - t0) / 1000;
        recRef.current = null;
        setRec(null);
        if (s < 1.5) return setStatus('That was too short. Press record, read the whole sentence, then stop.');
        setClips((c) => c.map((x, j) => (j === i ? { blob: new Blob(parts, { type: r.mimeType }), secs: s } : x)));
      };
      r.start();
      const timer = window.setInterval(() => {
        const ms = performance.now() - t0;
        setSecs(ms / 1000);
        if (ms > MAX_MS) r.stop();
      }, 100);
      recRef.current = { r, stream, t0, timer };
      setSecs(0);
      setRec(i);
    } catch (e) {
      setStatus(`Microphone unavailable: ${(e as Error).message}`);
    }
  };

  const save = async () => {
    const form = new FormData();
    clips.forEach((c, i) => c && form.append(`clip${i}`, c.blob, `clip${i}.webm`));
    setStatus('Learning your voice…');
    try {
      const r = await apiFetch('/v1/solomon/voice', { method: 'POST', body: form });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `error ${r.status}`);
      setEnrolled(true);
      setClips([null, null, null]);
      setStatus('Done. From now on I only take orders from your voice.');
    } catch (e) {
      setStatus(`Couldn't save it: ${(e as Error).message}`);
    }
  };

  const forget = async () => {
    await apiFetch('/v1/solomon/voice', { method: 'DELETE' }).catch(() => undefined);
    setEnrolled(false);
    setStatus('Forgotten. I answer any voice until you record again.');
  };

  const next = clips.findIndex((c) => !c);
  return (
    <div className="jv-scrim jv-dialog-scrim">
      <section className="jv-panel jv-dialog" role="dialog" aria-modal="true" aria-label="Your voice">
        <h2>Your voice</h2>
        <p>
          {enrolled
            ? 'I already know your voice. Record again to replace it.'
            : 'Read each sentence out loud in your normal voice. I use them to tell you apart from my own voice, videos and other people.'}
        </p>
        <ol className="jv-voice">
          {(lines.length ? lines : ['…', '…', '…']).map((line, i) => (
            <li key={i} className={rec === i ? 'rec' : clips[i] ? 'ok' : i === next ? 'next' : ''}>
              <span className="jv-voice-line">“{line}”</span>
              <button
                className="jv-icon"
                onClick={() => void record(i)}
                disabled={!lines.length || (rec !== null && rec !== i)}
                aria-label={rec === i ? 'Stop recording' : clips[i] ? 'Record again' : 'Record'}
              >
                {rec === i ? <Square size={16} /> : clips[i] ? <Check size={16} /> : <Mic size={16} />}
              </button>
              {rec === i && <small className="jv-voice-rec">● Recording {secs.toFixed(1)} s · click to stop</small>}
            </li>
          ))}
        </ol>
        <div className="jv-voice-actions">
          <button className="jv-reset jv-go" onClick={() => void save()} disabled={next !== -1 || rec !== null}>
            Save as my voice
          </button>
          {enrolled && <button className="jv-reset" onClick={() => void forget()}>Reset my voice</button>}
        </div>
        <p className="jv-voice-status" role="status">{status}</p>
        <footer className="jv-dialog-foot">
          <span />
          <button className="jv-reset" onClick={onClose} autoFocus>
            {enrolled ? 'Done' : 'Later'}
          </button>
        </footer>
      </section>
    </div>
  );
}
