/** Live machine and brain numbers for the side panels (/v1/solomon/stats). */
import { useEffect, useState } from 'react';
import { getJson } from './api';

const POLL_MS = 2500;
const CPU_POINTS = 40;

export type Stats = {
  cpu: number;
  ram_used: number;
  ram_total: number;
  model: string;
  reply_ms: number;
  uptime_s: number;
  actions?: { ts: number; tool: string; args: string; result: string }[];
};

/** The newest numbers, and the CPU readings behind the sparkline. */
export function useStats(): { stats: Stats | null; cpuHist: number[] } {
  const [stats, setStats] = useState<Stats | null>(null);
  const [cpuHist, setCpuHist] = useState<number[]>([]);
  useEffect(() => {
    const load = () =>
      void getJson<Stats>('/v1/solomon/stats').then((d) => {
        if (!d) return;
        setStats(d);
        setCpuHist((h) => [...h, d.cpu].slice(-CPU_POINTS));
      });
    load();
    const id = setInterval(load, POLL_MS);
    return () => clearInterval(id);
  }, []);
  return { stats, cpuHist };
}
