import { useEffect, useRef, type MutableRefObject } from 'react';
import { NeuralOrb } from '../lib/neuralOrb';
import { drawSphere, fire, makeMesh } from '../lib/neuralSphere';
import { OrbParams, demoFrame, resolveOrbState, type HudPhase, type OrbSignals, type OrbState } from '../lib/orbStates';
import './Orb.css';

/**
 * Solomon's core: rings (SVG rotated by CSS, crisp at any DPI) around the v3 neural
 * orb (WebGL, lib/neuralOrb.ts), with the classic canvas web as fallback. It only
 * shows what the assistant is doing; it is not a control.
 */
export function Orb({
  phase,
  signals,
  accent,
  style,
  label,
}: {
  phase: HudPhase;
  signals: MutableRefObject<OrbSignals>;
  accent: string;
  style: 'neural' | 'classic';
  /** What the assistant is doing, for screen readers. */
  label: string;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const phaseRef = useRef(phase);
  phaseRef.current = phase;
  const accentRef = useRef(accent);
  accentRef.current = accent;

  useEffect(() => {
    const canvas = canvasRef.current!;
    // The v3 neural orb needs WebGL2; without it (or if chosen in Settings) the classic web is drawn.
    const orb = style === 'neural' ? NeuralOrb.create(canvas) : null;
    const g = orb ? null : canvas.getContext('2d');
    const mesh = orb ? null : makeMesh();
    const orbParams = new OrbParams();
    const orbDemo = new URLSearchParams(window.location.search).has('orbdemo'); // tour of every state
    let orbState: OrbState = 'idle';
    let orbSince = 0;
    let lastT = 0;
    let lastPhase = '';
    let level = 0;
    let raf = 0;

    const frame = (t: number) => {
      raf = requestAnimationFrame(frame);
      const p = phaseRef.current;
      // The voice is the desktop app's, so there is no audio here to measure: the level is drawn.
      const voice = 0.35 + 0.25 * Math.sin(t / 90) * Math.sin(t / 233);
      const target = p === 'speaking' ? voice : p === 'listening' ? voice * 0.5 : 0;
      level += (target - level) * 0.25;

      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const size = canvas.clientWidth;
      if (canvas.width !== Math.round(size * dpr)) {
        canvas.width = canvas.height = Math.round(size * dpr);
      }

      if (orb && !orb.contextLost) {
        const o = signals.current;
        const tour = orbDemo ? demoFrame(t / 1000) : null;
        const state = tour?.state ?? resolveOrbState({ ...o, phase: p, now: t });
        if (state !== orbState) {
          orbState = state;
          orbSince = t;
        }
        const dt = lastT ? (t - lastT) / 1000 : 0;
        lastT = t;
        orb.render({
          t: t / 1000,
          dt,
          params: orbParams.step(state, dt),
          stateAge: (t - orbSince) / 1000,
          amp: tour ? tour.amp : p === 'speaking' ? level : 0,
          listen: tour ? tour.listen : p === 'listening' ? level : 0,
          sinceWake: tour ? tour.sinceWake : (t - o.wakeAt) / 1000,
          sinceDone: tour ? tour.sinceDone : (t - o.doneAt) / 1000,
          accent: accentRef.current,
        });
        return;
      }
      if (!g || !mesh) return;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, size, size);

      // Solomon's mind: synapses fire on each change of state, with the voice, and nonstop while thinking
      if (p !== lastPhase) {
        fire(mesh, p === 'thinking' ? 14 : p === 'idle' ? 2 : 8, 6);
        lastPhase = p;
      }
      const rate = p === 'thinking' ? 0.45 : p === 'idle' ? 0.012 : 0.03 + level * 0.9;
      if (Math.random() < rate) fire(mesh, 1 + Math.floor(level * 3), 4);
      drawSphere(g, mesh, size / 2, size * 0.26, t, level, accentRef.current);
    };
    raf = requestAnimationFrame(frame);
    return () => {
      cancelAnimationFrame(raf);
      orb?.dispose();
    };
  }, [signals, style]);

  return (
    <div className="jv-core" role="img" aria-label={label}>
      <svg viewBox="0 0 400 400" className="jv-rings" aria-hidden>
        <g className="r1"><circle cx="200" cy="200" r="192" strokeWidth="9" strokeDasharray="1.4 5.3" opacity=".55" /></g>
        <g className="r1"><circle cx="200" cy="200" r="192" strokeWidth="16" strokeDasharray="2.5 98" /></g>
        <g className="r2"><circle cx="200" cy="200" r="172" strokeWidth="2.5" strokeDasharray="290 70" /></g>
        <g className="r3"><circle cx="200" cy="200" r="156" strokeWidth="7" strokeDasharray="38 13" opacity=".3" /></g>
        <g className="r4"><circle cx="200" cy="200" r="140" strokeWidth="1.5" strokeDasharray="210 230" /></g>
        <g className="r5"><circle cx="200" cy="200" r="124" strokeWidth="3" strokeDasharray="60 120" opacity=".8" /></g>
        <circle cx="200" cy="200" r="112" strokeWidth="1" opacity=".5" />
        <g className="jv-spin"><circle cx="200" cy="200" r="132" strokeWidth="4" strokeDasharray="90 740" /></g>
      </svg>
      {/* remounted when the orb style changes: a canvas keeps its first context type */}
      <canvas key={style} ref={canvasRef} className="jv-canvas" />
    </div>
  );
}
