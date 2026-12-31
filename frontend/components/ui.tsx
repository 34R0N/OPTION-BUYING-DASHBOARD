'use client';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError, api, useStore, type Row } from '@/lib/store';

export function Panel({ title, right, children, className = '', body = 'p-3' }: { title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; body?: string }) {
  return (
    <section className={`panel flex flex-col ${className}`}>
      {title && <header className="flex min-h-9 flex-wrap items-center justify-between gap-2 border-b px-3 py-1.5"><h2 className="text-base font-semibold">{title}</h2>{right && <div className="flex flex-wrap items-center gap-2 text-dim">{right}</div>}</header>}
      <div className={`min-h-0 flex-1 ${body}`}>{children}</div>
    </section>
  );
}
export function Page({ title, note, right, children }: { title: string; note?: string; right?: ReactNode; children: ReactNode }) {
  return (
    <div className="space-y-3 p-3">
      <div className="flex flex-wrap items-end justify-between gap-3"><div><h1 className="text-lg font-semibold">{title}</h1>{note && <p className="max-w-3xl text-dim">{note}</p>}</div>{right}</div>
      {children}
    </div>
  );
}
export function Field({ label, hint, children, className = '' }: { label: string; hint?: string; children: ReactNode; className?: string }) {
  return <label className={`block ${className}`}><span className="mb-1 block text-xs text-dim">{label}</span>{children}{hint && <span className="mt-1 block text-xs text-dim">{hint}</span>}</label>;
}
/** Number box that lets the user clear and retype before it reports a value. */
export function Num({ value, onChange, min, max, step = 1, label, className = '' }: { value: number | null; onChange: (v: number) => void; min?: number; max?: number; step?: number; label?: string; className?: string }) {
  const [t, setT] = useState(String(value ?? ''));
  useEffect(() => { setT((x) => (x !== '' && Number(x) === value ? x : String(value ?? ''))); }, [value]);
  return <input type="number" inputMode="decimal" aria-label={label} className={`field ${className}`} value={t} min={min} max={max} step={step}
    onChange={(e) => { setT(e.target.value); if (e.target.value !== '' && !Number.isNaN(+e.target.value)) onChange(+e.target.value); }} onBlur={() => setT(String(value ?? ''))} />;
}
export function Select<T extends string | number>({ value, onChange, options, label, className = '' }: { value: T; onChange: (v: T) => void; options: readonly (readonly [T, string])[]; label?: string; className?: string }) {
  return <select aria-label={label} className={`field ${className}`} value={value} onChange={(e) => onChange(options.find((o) => String(o[0]) === e.target.value)![0])}>
    {options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select>;
}
export function Switch({ on, onChange, label, hide }: { on: boolean; onChange: (v: boolean) => void; label: string; hide?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)} className="inline-flex items-center gap-2 text-left">
      <span className={`relative h-4.5 w-8 shrink-0 rounded-full transition-colors ${on ? 'bg-accent-fill' : 'bg-[#45505a]'}`}><span className={`absolute top-0.5 size-3.5 rounded-full bg-white transition-[left] ${on ? 'left-4' : 'left-0.5'}`} /></span>
      {!hide && <span>{label}</span>}
    </button>
  );
}
export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: readonly (readonly [T, string])[] }) {
  return <div role="tablist" className="flex flex-wrap gap-1">{items.map(([v, t]) => (
    <button key={v} role="tab" aria-selected={v === value} onClick={() => onChange(v)} className={`rounded px-2.5 py-1 text-sm ${v === value ? 'bg-raised font-medium text-ink' : 'text-dim hover:text-ink'}`}>{t}</button>))}</div>;
}
const LIGHT: Row = { GREEN: ['bg-up', 'Connected'], RED: ['bg-down', 'Disconnected'], YELLOW: ['bg-warn', 'Partial'], GREY: ['bg-[#6b7680]', 'Not configured'] };
export function Light({ s, text }: { s: string; text?: ReactNode }) {
  const [c, t] = LIGHT[s] || LIGHT.GREY;
  return <span className="inline-flex items-center gap-1.5"><span className={`size-2 shrink-0 rounded-full ${c}`} aria-hidden /><span>{text ?? t}</span></span>;
}
export function Tag({ children, kind = 'plain' }: { children: ReactNode; kind?: 'plain' | 'up' | 'down' | 'warn' | 'info' }) {
  const c = { plain: 'border-[#45505a] text-dim', up: 'border-up/50 text-up', down: 'border-down/50 text-down', warn: 'border-warn/50 text-warn', info: 'border-accent/50 text-accent' }[kind];
  return <span className={`inline-block rounded border px-1.5 text-xs font-medium leading-[18px] ${c}`}>{children}</span>;
}
export const Empty = ({ children }: { children: ReactNode }) => <p className="px-3 py-5 text-center text-dim">{children}</p>;
export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return (
    <dialog ref={ref} onCancel={(e) => { e.preventDefault(); onClose(); }} className={`panel max-h-[90vh] w-[calc(100vw-24px)] overflow-auto shadow-2xl ${wide ? 'max-w-5xl' : 'max-w-xl'}`}>
      <header className="sticky top-0 z-10 flex items-center justify-between border-b bg-panel px-4 py-2.5"><h2 className="text-base font-semibold">{title}</h2><button className="btn" onClick={onClose}>Close</button></header>
      <div className="p-4">{children}</div>
    </dialog>
  );
}
export function Confirm() {
  const ask = useStore((s) => s.ask), ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (ask) ref.current?.showModal(); }, [ask]);
  if (!ask) return null;
  return (
    <dialog ref={ref} role="alertdialog" onCancel={(e) => { e.preventDefault(); ask.done(false); }} className="panel w-[calc(100vw-24px)] max-w-md p-5 shadow-2xl">
      <h2 className="text-lg font-semibold">{ask.title}</h2><p className="mt-2 whitespace-pre-line text-dim">{ask.body}</p>
      <div className="mt-5 flex justify-end gap-2"><button autoFocus className="btn" onClick={() => ask.done(false)}>Cancel</button><button className={`btn ${ask.danger ? 'btn-danger' : 'btn-main'}`} onClick={() => ask.done(true)}>{ask.action}</button></div>
    </dialog>
  );
}
export function Toasts() {
  const t = useStore((s) => s.toasts);
  return <div aria-live="polite" className="fixed right-3 bottom-3 z-50 flex w-[min(380px,calc(100vw-24px))] flex-col gap-2">{t.map((x) => (
    <div key={x.id} className={`rounded border bg-raised px-3 py-2 shadow-xl ${x.bad ? 'border-down' : 'border-[#45505a]'}`}>{x.text}</div>))}</div>;
}
/** Load a resource, and load it again when one of the given live topics fires. */
export function useApi<T = any>(path: string | null, topics: string[] = [], every = 0) {
  const [data, setData] = useState<T | null>(null), [error, setError] = useState<string | null>(null);
  const key = useStore((s) => topics.map((t) => s.bump[t] || 0).join()), seq = useRef(0);
  const load = useCallback(async () => {
    if (!path) return;
    const me = ++seq.current;
    try { const d = await api<T>(path); if (me === seq.current) { setData(d); setError(null); } } catch (e) { if (me === seq.current && (e as ApiError).status !== 401) setError((e as Error).message); }
  }, [path]);
  useEffect(() => { const t = setTimeout(load, 60); return () => clearTimeout(t); }, [load, key]);
  useEffect(() => { if (!every) return; const t = setInterval(load, every); return () => clearInterval(t); }, [load, every]);
  return { data, error, load };
}
export const Failed = ({ error }: { error: string | null }) => (error ? <p role="alert" className="rounded border border-down px-3 py-2 text-down">{error}</p> : null);
