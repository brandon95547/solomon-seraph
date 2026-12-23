import { useEffect, useState } from 'react';
import { getJson } from '../lib/api';
import { Drawer } from './Drawer';
import './ActionsDrawer.css';

type Action = { ts: number; channel: string; tool: string; args: string; result: string };

/** Everything Solomon did, read from the server each time the drawer opens. */
export function ActionsDrawer({ onClose }: { onClose: () => void }) {
  const [actions, setActions] = useState<Action[]>([]);
  useEffect(() => {
    void getJson<{ actions: Action[] }>('/v1/solomon/actions?limit=150').then((d) => setActions(d?.actions ?? []));
  }, []);
  return (
    <Drawer title="Activity" label="Activity log" wide onClose={onClose}>
      <p className="jv-hint">Every tool Solomon used, newest first. Secrets and codes are hidden.</p>
      {actions.length === 0 && <p className="jv-hint">Nothing yet.</p>}
      <ol className="jv-actions">
        {actions.map((a, i) => (
          <li key={i}>
            <div>
              <b>{a.tool}</b>
              <time>
                {new Date(a.ts * 1000).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })} · {a.channel}
              </time>
            </div>
            {a.args !== '{}' && <code>{a.args}</code>}
            <span>{a.result}</span>
          </li>
        ))}
      </ol>
    </Drawer>
  );
}
