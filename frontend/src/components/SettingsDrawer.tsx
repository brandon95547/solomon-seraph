import type React from 'react';
import { ACCENTS, DEFAULTS, type Accent, type Settings } from '../lib/settings';
import { Drawer } from './Drawer';
import { VoicePicker } from './VoicePicker';
import './SettingsDrawer.css';

/** The HUD's look, Solomon's voice, and the way into the Voice ID setup. */
export function SettingsDrawer({
  settings,
  update,
  onVoiceSetup,
  onClose,
}: {
  settings: Settings;
  update: (patch: Partial<Settings>) => void;
  onVoiceSetup: () => void;
  onClose: () => void;
}) {
  return (
    <Drawer title="Settings" label="Solomon settings" onClose={onClose}>
      <fieldset>
        <legend>Theme</legend>
        <div className="jv-swatches">
          {(Object.keys(ACCENTS) as Accent[]).map((k) => (
            <button
              key={k}
              className={settings.accent === k ? 'on' : ''}
              style={{ '--sw': ACCENTS[k].c } as React.CSSProperties}
              onClick={() => update({ accent: k })}
              aria-label={ACCENTS[k].label}
              aria-pressed={settings.accent === k}
            />
          ))}
        </div>
      </fieldset>

      <label>
        Core
        <select value={settings.orb} onChange={(e) => update({ orb: e.target.value as Settings['orb'] })}>
          <option value="neural">Neural orb (dust cloud, reacts to every state)</option>
          <option value="classic">Classic web (lighter, no WebGL)</option>
        </select>
      </label>

      <VoicePicker />

      <fieldset>
        <legend>Your voice</legend>
        <button className="jv-reset" onClick={onVoiceSetup}>
          Record or reset my voice
        </button>
      </fieldset>

      <button className="jv-reset" onClick={() => update(DEFAULTS)}>
        Reset to defaults
      </button>
    </Drawer>
  );
}
