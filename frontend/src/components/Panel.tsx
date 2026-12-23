import { useState, type ReactNode } from 'react';
import { ChevronDown } from 'lucide-react';
import './Panel.css';

const KEY = 'solomon.folded';

function savedFolds(): Record<string, boolean> {
  try {
    return JSON.parse(localStorage.getItem(KEY) || '{}');
  } catch {
    return {};
  }
}

/** A side panel that folds down to its title and a one-line summary, remembered between visits. */
export function Panel({
  id,
  title,
  label,
  summary,
  summaryWhenOpen = false,
  live = false,
  children,
}: {
  /** Names the panel in the saved folds and in its class (jv-<id>). */
  id: string;
  title: string;
  label: string;
  summary?: ReactNode;
  summaryWhenOpen?: boolean;
  /** Changes are read out by screen readers. */
  live?: boolean;
  /** One element: the body animates its height. */
  children: ReactNode;
}) {
  const [folded, setFolded] = useState(() => !!savedFolds()[id]);
  const toggle = () => {
    const next = !folded;
    setFolded(next);
    try {
      localStorage.setItem(KEY, JSON.stringify({ ...savedFolds(), [id]: next }));
    } catch {
      /* private mode: the fold just isn't remembered */
    }
  };
  return (
    <aside className={`jv-panel jv-${id} ${folded ? 'jv-folded' : ''}`} aria-label={label} aria-live={live ? 'polite' : undefined}>
      <button className="jv-fold" onClick={toggle} aria-expanded={!folded}>
        <h2>{title}</h2>
        {(folded || summaryWhenOpen) && summary}
        <ChevronDown className="jv-chev" size={16} aria-hidden />
      </button>
      <div className="jv-body" inert={folded}>
        {children}
      </div>
    </aside>
  );
}
