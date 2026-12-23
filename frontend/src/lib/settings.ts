/** The HUD's look, kept in this browser. Everything else Solomon remembers lives on the server. */
import { useCallback, useState } from 'react';
import { paletteColor } from './palette';

export const ACCENTS = {
  // Solomon's own color comes from the palette (index.css); the rest are choices.
  solomon: { label: 'Solomon violet', get c() { return paletteColor('--sol-violet'); } },
  neon: { label: 'Neon blue', c: '#2f9bff' },
  arc: { label: 'Arc cyan', c: '#3ee6ff' },
  gold: { label: 'Gold', c: '#ffc247' },
  emerald: { label: 'Emerald', c: '#3dffa8' },
} as const;
export type Accent = keyof typeof ACCENTS;

export type Settings = {
  accent: Accent;
  orb: 'neural' | 'classic'; // neural = v3 particle orb (WebGL), classic = filament web
};

export const DEFAULTS: Settings = { accent: 'solomon', orb: 'neural' };

const KEY = 'solomon.settings';
// Marks settings saved by Solomon; ones from before it start again on its violet.
const SAVED_BY = 3;

/** Only what the HUD still reads: a saved blob from an older build holds much more. */
export function readSettings(raw: string | null): Settings {
  try {
    const saved = JSON.parse(raw || '{}');
    return {
      accent: saved.solomon === SAVED_BY && saved.accent in ACCENTS ? saved.accent : DEFAULTS.accent,
      orb: saved.orb === 'classic' ? 'classic' : DEFAULTS.orb,
    };
  } catch {
    return DEFAULTS;
  }
}

export function useSettings(): [Settings, (patch: Partial<Settings>) => void] {
  const [settings, setSettings] = useState(() => readSettings(localStorage.getItem(KEY)));
  const update = useCallback(
    (patch: Partial<Settings>) =>
      setSettings((s) => {
        const next = { ...s, ...patch };
        try {
          localStorage.setItem(KEY, JSON.stringify({ ...next, solomon: SAVED_BY }));
        } catch {
          /* private mode: settings just don't persist */
        }
        return next;
      }),
    [],
  );
  return [settings, update];
}
