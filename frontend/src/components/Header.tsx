import { useEffect, useState } from 'react';
import { History, Settings2 } from 'lucide-react';
import './Header.css';

/** The top bar: Solomon's name, the clock, and the ways into the activity log and Settings. */
export function Header({ online, onActions, onSettings }: { online: boolean; onActions: () => void; onSettings: () => void }) {
  return (
    <header className="jv-top">
      <div>
        <div className="jv-brand">SOLOMON</div>
        <div className="jv-sub">Neural interface · {online ? 'online' : 'offline'}</div>
      </div>
      <div className="jv-top-right">
        <Clock />
        <button className="jv-icon" onClick={onActions} aria-label="Activity log" title="Everything Solomon did">
          <History size={18} />
        </button>
        <button className="jv-icon" onClick={onSettings} aria-label="Settings">
          <Settings2 size={18} />
        </button>
      </div>
    </header>
  );
}

/** Ticks by itself, so the second hand redraws only the clock. */
function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);
  return (
    <div className="jv-clock" aria-label="Current time">
      <span>{now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
      <small>{now.toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' })}</small>
    </div>
  );
}
