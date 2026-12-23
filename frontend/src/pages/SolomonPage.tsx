// The page's own sheet comes first: the components' rules build on it.
import './SolomonPage.css';
import { useCallback, useEffect, useRef, useState } from 'react';
import type React from 'react';
import { Crosshair, Eye } from 'lucide-react';
import { apiFetch, getJson } from '../lib/api';
import { fetchHistory, transcriptLines, type HistoryEntry } from '../lib/history';
import { beatFor, phaseOf, quietSignals } from '../lib/orbStates';
import { ACCENTS, useSettings } from '../lib/settings';
import { useAsk } from '../lib/useAsk';
import { useEvents } from '../lib/useEvents';
import { ActionsDrawer } from '../components/ActionsDrawer';
import { AskBar } from '../components/AskBar';
import { Header } from '../components/Header';
import { Orb } from '../components/Orb';
import { SettingsDrawer } from '../components/SettingsDrawer';
import { SidePanels } from '../components/SidePanels';
import { Transcript } from '../components/Transcript';
import { IN_APP, VisionMode, visionFrame } from '../components/VisionMode';
import { VoiceSetup } from '../components/VoiceSetup';

/**
 * Solomon's HUD: a window onto the one assistant, the desktop app. The app listens,
 * thinks and speaks; this page shows its state on the orb, shows the transcript the
 * server keeps, takes typed requests, and holds the settings.
 */

const STATUS: Record<string, string> = {
  starting: 'Starting',
  idle: 'Say “Solomon”',
  hearing: 'Hearing you',
  thinking: 'Processing',
  speaking: 'Speaking',
  paused: 'Paused',
  error: 'Something went wrong',
  offline: 'Offline',
};
// A tool that moves the mouse or opens a window: the camera gets out of the way.
const DRIVES_THE_MAC = /^(desktop_|open_app|open_website)/;

export function SolomonPage() {
  const [settings, update] = useSettings();
  const [drawer, setDrawer] = useState<'settings' | 'actions' | null>(null);

  // Voice ID setup: records the owner's voice. Opens by itself on the first run.
  const [voiceSetup, setVoiceSetup] = useState(() => !localStorage.getItem('solomon.toured'));
  // Whether a voiceprint is learned: until it is, anyone's voice is obeyed (shown in System).
  const [voiceId, setVoiceId] = useState<boolean | null>(null);
  const checkVoiceId = useCallback(() => {
    void getJson<{ enrolled: boolean }>('/v1/solomon/voice').then((d) => d && setVoiceId(!!d.enrolled));
  }, []);
  useEffect(checkVoiceId, [checkVoiceId]);
  const closeVoiceSetup = () => {
    localStorage.setItem('solomon.toured', '1');
    setVoiceSetup(false);
    checkVoiceId();
  };

  // Vision mode: the webcam fills the screen and each typed question carries one frame.
  const [vision, setVision] = useState(false);
  const visionRef = useRef(vision);
  visionRef.current = vision;
  const [visionFloat, setVisionFloat] = useState<'none' | 'pip' | 'page' | 'app'>('none');
  const visionMini = useRef<(() => void) | null>(null);
  useEffect(() => {
    // the desktop app floats its window small and on top while vision is minimized
    if (IN_APP)
      void apiFetch(`/v1/solomon/vision?on=${vision}&mini=${vision && visionFloat === 'app'}`, { method: 'POST' }).catch(() => undefined);
  }, [vision, visionFloat]);

  const live = useEvents({ voiceSetup: () => setVoiceSetup(true), vision: setVision });

  // The transcript is the server's: read again whenever its newest line changes.
  const [entries, setEntries] = useState<HistoryEntry[]>([]);
  useEffect(() => {
    void fetchHistory().then(setEntries);
  }, [live.historyAt]);

  const signals = useRef(quietSignals());
  const typed = useAsk({
    entries,
    signals,
    frame: () => visionFrame.grab(),
    onToolStart: (name) => {
      if (visionRef.current && DRIVES_THE_MAC.test(name)) visionMini.current?.();
    },
    onSettled: live.poll,
  });

  // Pilot mode: Solomon drives the Mac; the server owns it, so this only mirrors and switches it.
  const togglePilot = () =>
    void apiFetch(`/v1/solomon/pilot?on=${!live.pilot}`, { method: 'POST' })
      .then(live.poll)
      .catch(() => undefined);

  // The orb's one-off beats follow the desktop app's voice; a typed turn sets its own.
  const lastState = useRef(live.state);
  useEffect(() => {
    const beat = beatFor(lastState.current, live.state);
    if (beat) signals.current[beat] = performance.now();
    lastState.current = live.state;
  }, [live.state]);
  useEffect(() => {
    if (!typed.busy) signals.current.tools = live.pilotRunning ? 1 : 0;
  }, [live.pilotRunning, typed.busy]);

  const working = typed.busy || live.pilotRunning;
  const phase = working ? 'thinking' : phaseOf(live.state);
  const statusText = typed.busy ? STATUS.thinking : live.pilotRunning ? 'Pilot at work' : STATUS[live.state] ?? live.state;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (drawer) setDrawer(null);
      else typed.stop();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [drawer, typed.stop]);

  const lines = transcriptLines(entries, typed.turn);
  return (
    <div
      className={`jv jv-${phase} ${vision && visionFloat === 'none' ? 'jv-vision-full' : ''} ${vision && visionFloat === 'app' ? 'jv-vision-mini' : ''}`}
      style={{ '--acc': ACCENTS[settings.accent].c } as React.CSSProperties}
    >
      {vision && (
        <VisionMode
          onExit={() => setVision(false)}
          onFloat={setVisionFloat}
          miniRef={visionMini}
          busy={typed.busy}
          onGesture={(g) => {
            if (g === 'stop') typed.stop(); // open palm held while a typed answer arrives
            else void typed.ask('What is this?'); // finger held up: ask about what's in view
          }}
        />
      )}
      {vision && visionFloat === 'none' && (
        <div className="jv-captions" aria-live="polite">
          {lines.slice(-2).map((l, i) => (
            <p key={i} className={`jv-cap jv-cap-${l.role}`}>
              {l.text || '···'}
            </p>
          ))}
        </div>
      )}
      <div className="jv-grid" aria-hidden />
      <div className="jv-splash" aria-hidden>
        <div className="jv-brand">SOLOMON</div>
      </div>

      <Header online={live.state !== 'offline'} onActions={() => setDrawer('actions')} onSettings={() => setDrawer('settings')} />

      <main className="jv-stage">
        <Transcript lines={lines} />

        <div className="jv-core-wrap">
          <Orb phase={phase} signals={signals} accent={ACCENTS[settings.accent].c} style={settings.orb} label={`Solomon: ${statusText}`} />
          <div className="jv-status" role="status">
            <span className="jv-dot" />
            {statusText}
          </div>
          <div className="jv-mode-pills">
            <button className={`jv-vis-pill ${vision ? 'jv-on' : ''}`} onClick={() => setVision((v) => !v)} aria-pressed={vision} title="Vision mode: show Solomon anything through your webcam, then type your question">
              <Eye size={16} aria-hidden /> {vision ? 'Exit vision' : 'Vision mode'}
            </button>
            <button
              className={`jv-vis-pill ${live.pilot ? 'jv-on' : ''}`}
              onClick={togglePilot}
              aria-pressed={!!live.pilot}
              title="Pilot mode: tell Solomon what to do and it drives your mouse and keyboard. Esc twice stops it."
            >
              <Crosshair size={16} aria-hidden /> {live.pilot ? `Pilot · ${live.pilot.slice(0, 28)}` : 'Pilot mode'}
            </button>
          </div>
        </div>

        <SidePanels phase={phase} statusText={statusText} voiceId={voiceId} />
      </main>

      <AskBar busy={typed.busy} error={typed.error} onAsk={typed.ask} onStop={typed.stop} />

      {drawer === 'actions' && <ActionsDrawer onClose={() => setDrawer(null)} />}
      {voiceSetup && <VoiceSetup onClose={closeVoiceSetup} />}
      {drawer === 'settings' && (
        <SettingsDrawer
          settings={settings}
          update={update}
          onClose={() => setDrawer(null)}
          onVoiceSetup={() => {
            setDrawer(null);
            setVoiceSetup(true);
          }}
        />
      )}
    </div>
  );
}
