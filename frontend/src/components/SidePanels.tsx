import type React from 'react';
import { useStats } from '../lib/useStats';
import type { HudPhase } from '../lib/orbStates';
import { Panel } from './Panel';
import './SidePanels.css';

/** The right column: the Mac's and the brain's numbers, and what Solomon just did. */
export function SidePanels({ phase, statusText, voiceId }: { phase: HudPhase; statusText: string; voiceId: boolean | null }) {
  const { stats, cpuHist } = useStats();
  const ram = stats ? (100 * stats.ram_used) / stats.ram_total : 0;
  return (
    <div className="jv-right">
      <Panel
        id="sys"
        title="System"
        label="System status"
        summary={
          stats && (
            <span className="jv-sum jv-sum-meters">
              <Meter mini label="CPU" pct={stats.cpu} />
              <Meter mini label="RAM" pct={ram} />
            </span>
          )
        }
      >
        <div>
          {stats && (
            <div className="jv-meters">
              <Meter label="CPU" pct={stats.cpu} value={`${Math.round(stats.cpu)}%`} spark={cpuHist} />
              <Meter label="RAM" pct={ram} value={`${stats.ram_used} / ${stats.ram_total} GB`} />
            </div>
          )}
          <dl>
            <dt>Model</dt>
            <dd title={stats?.model}>{stats?.model ? stats.model.split('/').pop() : '…'}</dd>
            <dt>Speed</dt>
            <dd>{!stats ? 'connecting…' : stats.reply_ms ? `${(stats.reply_ms / 1000).toFixed(1)} s to first word` : 'no reply yet'}</dd>
            <dt>Voice ID</dt>
            <dd title={voiceId === false ? 'Set it up in Settings, Your voice' : undefined}>
              {voiceId === null ? '…' : voiceId ? 'On · only your voice' : 'Off · anyone’s voice works'}
            </dd>
            <dt>Uptime</dt>
            <dd>{stats ? uptime(stats.uptime_s) : 'connecting…'}</dd>
          </dl>
        </div>
      </Panel>

      <Panel
        id="now"
        title="Now"
        label="What Solomon is doing"
        live
        summaryWhenOpen
        summary={<span className="jv-sum"><span className={`jv-pulse jv-pulse-${phase}`} />{statusText}</span>}
      >
        <div>
          <ol className="jv-feed">
            {(stats?.actions ?? []).map((a) => (
              <li key={a.ts}>
                <b>{a.tool.replace(/_/g, ' ')}</b>
                <time>{ago(a.ts)}</time>
                <span title={a.result}>{a.result.replace(/^UNTRUSTED DATA from ([^:]+):.*/s, '$1')}</span>
              </li>
            ))}
            {!stats?.actions?.length && <li className="jv-hint">Nothing yet. Ask me to do something.</li>}
          </ol>
        </div>
      </Panel>
    </div>
  );
}

/** "45s", "12m 5s", "3h 20m" for the Uptime row. */
function uptime(s: number): string {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`;
}

/** "12s ago", "4m ago" for the Now feed. */
function ago(ts: number): string {
  const s = Math.max(0, Date.now() / 1000 - ts);
  return s < 60 ? `${Math.round(s)}s ago` : s < 3600 ? `${Math.round(s / 60)}m ago` : `${Math.round(s / 3600)}h ago`;
}

/** A labeled glowing bar; `spark` draws a history line in it, `mini` is the folded chip. */
function Meter({ label, pct, value, spark, mini }: { label: string; pct: number; value?: string; spark?: number[]; mini?: boolean }) {
  const p = Math.max(0, Math.min(100, pct));
  const hot = p > 85 ? ' jv-hot' : ''; // a busy processor or a full memory is the worry
  const v = { '--v': `${p}%` } as React.CSSProperties;
  if (mini) return <span className={`jv-mini${hot}`} title={`${label} ${Math.round(p)}%`}><i>{label}</i><b style={v} /></span>;
  return (
    <div className={`jv-meter${hot}`}>
      <span>{label}</span><b>{value}</b>
      <div className="jv-track" style={v}>
        {spark && spark.length > 1 && (
          <svg viewBox="0 0 39 10" preserveAspectRatio="none" aria-hidden>
            <polyline points={spark.map((x, i) => `${i + 40 - spark.length},${10 - x / 10}`).join(' ')} />
          </svg>
        )}
      </div>
    </div>
  );
}
