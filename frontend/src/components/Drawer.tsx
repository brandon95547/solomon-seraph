import type { ReactNode } from 'react';
import { X } from 'lucide-react';
import './Drawer.css';

/** A panel that slides in from the right over the HUD. A click beside it closes it. */
export function Drawer({
  title,
  label,
  wide = false,
  onClose,
  children,
}: {
  title: string;
  label: string;
  wide?: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <div className="jv-scrim" onClick={onClose}>
      <aside className={`jv-drawer ${wide ? 'jv-drawer-wide' : ''}`} role="dialog" aria-modal="true" aria-label={label} onClick={(e) => e.stopPropagation()}>
        <div className="jv-drawer-head">
          <h2>{title}</h2>
          <button className="jv-icon" onClick={onClose} aria-label={`Close ${title.toLowerCase()}`} autoFocus>
            <X size={18} />
          </button>
        </div>
        {children}
      </aside>
    </div>
  );
}
