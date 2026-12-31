'use client';
import { create } from 'zustand';

export type Row = Record<string, any>;
export type Leg = { ltp: number | null; bid: number | null; ask: number | null; bid_qty: number | null; ask_qty: number | null; oi: number | null; oi_chg: number | null;
  volume: number | null; iv: number | null; delta: number | null; gamma: number | null; theta: number | null; vega: number | null; computed?: boolean };
export type ChainRow = { strike: number; ce: Leg | null; pe: Leg | null };
export type Quote = { ltp: number; prev: number | null };
export type Status = { label: 'SIMULATED' | 'LIVE' | 'DELAYED' | 'CLOSED' | 'CONNECTING' | 'DOWN'; detail: string; kind: 'SIM' | 'MARKET'; source: string | null; source_key: string;
  ts: string | null; age: number | null; error: string | null; warning: string | null; transport: string; session: { state: string; label: string; calendar_ok: boolean } };
export type Frame = {
  mode: string; now: string;
  market: { status: Status; spot: Quote | null; vix: Quote | null; fut: (Quote & { symbol: string; volume: number | null; oi: number | null; depth?: { bids: number[][]; asks: number[][] } }) | null;
    expiry: string | null; expiries: string[]; stats: Record<string, number | null>; lot: number | null; chain: { ts: string; age: number; rows: ChainRow[] } | null; bar: number[] | null };
  account: Row; positions: Row[]; pending: Row[]; halt: Row; risk: Row; brokers: Record<string, Row>; strategies: Record<string, Row>; system: Row;
};
type Ask = { title: string; body: string; action: string; danger?: boolean; done: (ok: boolean) => void };
type State = {
  frame: Frame | null; link: 'connecting' | 'open' | 'lost'; bump: Record<string, number>; toasts: { id: number; text: string; bad: boolean }[];
  ask: Ask | null; pick: { strike: number; opt: 'CE' | 'PE' } | null; perf: Row | null;
};
export const useStore = create<State>(() => ({ frame: null, link: 'connecting', bump: {}, toasts: [], ask: null, pick: null, perf: null }));
const set = useStore.setState;

let n = 0;
export function toast(text: string, bad = false) {
  const id = ++n;
  set((s) => ({ toasts: [...s.toasts.slice(-3), { id, text, bad }] }));
  setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), bad ? 9000 : 5000);
}
export const confirm = (q: Omit<Ask, 'done'>) =>
  new Promise<boolean>((res) => set({ ask: { ...q, done: (ok) => { set({ ask: null }); res(ok); } } }));

export class ApiError extends Error { constructor(m: string, public status: number) { super(m); } }
export async function api<T = any>(path: string, method = 'GET', body?: unknown): Promise<T> {
  let r: Response;
  if (method === 'GET') body = undefined;
  try {
    r = await fetch('/api/' + path, { method, headers: body !== undefined ? { 'Content-Type': 'application/json' } : {}, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch { throw new ApiError('The terminal server is not reachable', 0); }
  const d = await r.json().catch(() => null);
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith('auth/')) location.reload();
    const e = d?.detail;
    throw new ApiError(Array.isArray(e) ? e.map((x: Row) => `${x.loc?.slice(1).join(' ')}: ${x.msg}`).join('. ') : e || `The server answered ${r.status}`, r.status);
  }
  return d;
}
/** Run an action, show its error as a toast, and return null when it failed. */
export async function act<T = any>(path: string, method = 'POST', body: unknown = {}, done?: string): Promise<T | null> {
  try { const r = await api<T>(path, method, body); if (done) toast(done); return r; } catch (e) { toast((e as Error).message, true); return null; }
}

let sock: WebSocket | null = null, wait = 1000, last = 0, watchdog: ReturnType<typeof setInterval> | null = null;
export function connect() {
  sock?.close();
  const s = (sock = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`));
  s.onopen = () => { wait = 1000; last = Date.now(); set((x) => ({ link: 'open', bump: Object.fromEntries(Object.entries(x.bump).map(([k, v]) => [k, v + 1])) })); };
  s.onmessage = (e) => {
    last = Date.now();
    const m = JSON.parse(e.data);
    if (m.topic === 'frame') return set({ frame: m.data });
    set((x) => ({ bump: { ...x.bump, [m.topic]: (x.bump[m.topic] || 0) + 1 } }));
    if (m.topic === 'audit' && ['error', 'warn'].includes(m.data?.level) && m.data.category !== 'order') toast(m.data.message, m.data.level === 'error');
  };
  s.onclose = (e) => {
    if (sock !== s) return;
    set({ link: 'lost' });
    if (e.code === 4401) return location.reload();
    setTimeout(connect, wait); wait = Math.min(wait * 2, 15000);
  };
  // A half-open socket keeps old prices on screen without closing, so treat silence as a lost link.
  watchdog ??= setInterval(() => { if (sock?.readyState === 1 && Date.now() - last > 6000) sock.close(); }, 2000);
}
