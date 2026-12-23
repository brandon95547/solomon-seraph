import { useEffect, useRef, useState } from 'react';
import { Play, Square } from 'lucide-react';
import { getJson, postJson } from '../lib/api';

/** Solomon's voice: one of the server's natural voices, heard before it is chosen.
 * The server keeps the choice, so the desktop app speaks with it too. */
type Voices = { voices: { id: string; label: string }[]; voice: string };

const SAMPLE = 'Hello, I am Solomon. Say my name, and tell me what to do.';

export function VoicePicker() {
  const [data, setData] = useState<Voices | null>(null);
  const [playing, setPlaying] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    void getJson<Voices>('/v1/solomon/voices').then((d) => d && setData(d));
    return () => audioRef.current?.pause();
  }, []);

  const choose = (voice: string) => {
    setData((d) => d && { ...d, voice });
    void postJson('/v1/solomon/voices', { voice }).catch(() => undefined);
  };

  const sample = async () => {
    if (playing) {
      audioRef.current?.pause();
      return setPlaying(false);
    }
    if (!data) return;
    setPlaying(true);
    try {
      const r = await postJson('/v1/solomon/speak', { text: SAMPLE, voice: data.voice });
      if (!r.ok) throw new Error(String(r.status));
      const url = URL.createObjectURL(await r.blob());
      const a = new Audio(url);
      audioRef.current = a;
      a.onended = a.onpause = () => (URL.revokeObjectURL(url), setPlaying(false));
      await a.play();
    } catch {
      setPlaying(false);
    }
  };

  if (!data) return null;
  return (
    <label>
      Voice
      <span className="jv-row">
        <select value={data.voice} onChange={(e) => choose(e.target.value)}>
          {data.voices.map((v) => (
            <option key={v.id} value={v.id}>
              {v.label}
            </option>
          ))}
        </select>
        <button type="button" className="jv-icon" onClick={sample} aria-label={playing ? 'Stop the sample' : 'Play a sample'}>
          {playing ? <Square size={16} /> : <Play size={16} />}
        </button>
      </span>
    </label>
  );
}
