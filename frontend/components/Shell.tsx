'use client';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { act, api, connect, confirm, useStore, type Quote } from '@/lib/store';
import { DASH, num, signed, time, tone } from '@/lib/fmt';
import { Confirm, Field, Light, Tag, Toasts, useApi } from './ui';

const NAV = [['/', 'Dashboard'], ['/option-chain/', 'Option Chain'], ['/execution/', 'Execution Panel'], ['/brokers/', 'Broker Connections'], ['/workspaces/?w=1', 'Broker Workspace 1'], ['/workspaces/?w=2', 'Broker Workspace 2'],
  ['/llm/', 'LLM Management'], ['/strategies/', 'Strategy Management'], ['/risk/', 'Risk Management'], ['/journal/', 'Trade Journal'], ['/settings/', 'Settings']];

function Gate({ setup, done }: { setup: boolean; done: () => void }) {
  const [pw, setPw] = useState(''), [again, setAgain] = useState(''), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  return (
    <main className="grid min-h-screen place-items-center p-4">
      <form className="panel w-full max-w-sm space-y-4 p-6" onSubmit={async (e) => {
        e.preventDefault();
        if (setup && pw !== again) return setErr('The two passwords differ');
        setBusy(true);
        try { await api(setup ? 'auth/setup' : 'auth/login', 'POST', { password: pw }); done(); } catch (x) { setErr((x as Error).message); }
        setBusy(false);
      }}>
        <div><h1 className="text-lg font-semibold">NIFTY paper terminal</h1><p className="text-dim">{setup ? 'Choose a password. It protects your broker and LLM keys on this computer.' : 'Sign in to continue.'}</p></div>
        <Field label="Password"><input className="field" type="password" autoFocus minLength={8} required autoComplete={setup ? 'new-password' : 'current-password'} value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
        {setup && <Field label="Password again"><input className="field" type="password" required autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} /></Field>}
        {err && <p role="alert" className="text-down">{err}</p>}
        <button className="btn btn-main w-full" disabled={busy}>{setup ? 'Create password' : 'Sign in'}</button>
      </form>
    </main>
  );
}

function Price({ name, q, big }: { name: string; q: Quote | null | undefined; big?: boolean }) {
  const ch = q && q.prev ? q.ltp - q.prev : null;
  return <div className="whitespace-nowrap"><div className="text-xs text-dim">{name}</div><div className={`leading-tight font-semibold ${big ? 'text-[19px]' : 'text-[15px]'}`}>{num(q?.ltp)}{' '}
    <span className={`text-xs font-medium ${tone(ch)}`}>{signed(ch)}{ch != null && ` (${signed((ch / q!.prev!) * 100)}%)`}</span></div></div>;
}

export function DataTag() {
  const st = useStore((s) => s.frame?.market.status);
  if (!st) return null;
  const kind = ({ LIVE: 'up', SIMULATED: 'warn', DELAYED: 'warn', CLOSED: 'plain', CONNECTING: 'info', DOWN: 'down' } as const)[st.label];
  return <span title={st.detail}><Tag kind={kind}>{st.label}</Tag></span>;
}

/** Hold for 1.5 seconds. A different gesture from the square-off button's dialog, so neither can be confused with the other. */
function Emergency() {
  const [on, setOn] = useState(false), t = useRef<ReturnType<typeof setTimeout> | null>(null);
  const start = () => { if (t.current) return; setOn(true); t.current = setTimeout(() => { stop(); act('emergency', 'POST', { confirm: true }); }, 1500); };
  const stop = () => { if (t.current) clearTimeout(t.current); t.current = null; setOn(false); };
  return <button title="Hold for 1.5 seconds: stops all trading, then closes every paper position, even without fresh prices" className="btn relative overflow-hidden border-down text-down select-none"
    onPointerDown={start} onPointerUp={stop} onPointerLeave={stop} onKeyDown={(e) => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) { e.preventDefault(); start(); } }} onKeyUp={stop} onBlur={stop}>
    <span className={`absolute inset-y-0 left-0 bg-down-fill ${on ? 'w-full transition-[width] duration-[1500ms] ease-linear' : 'w-0'}`} aria-hidden /><span className={`relative ${on ? 'text-white' : ''}`}>{on ? 'Keep holding' : 'Emergency stop (hold)'}</span></button>;
}

function Top({ menu }: { menu: () => void }) {
  const f = useStore((s) => s.frame), link = useStore((s) => s.link), m = f?.market;
  const { data: an } = useApi('analysis?tf=5', [], 10000);
  const mood = an?.sentiment?.label;
  return (
    <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b bg-panel px-3 py-2">
      <button className="btn lg:hidden" onClick={menu}>Menu</button>
      <Price name="NIFTY 50" q={m?.spot} big />
      <Price name="Futures" q={m?.fut} />
      <Price name="India VIX" q={m?.vix} />
      <div><div className="text-xs text-dim">Direction, 5 min</div><div className={`text-[15px] font-semibold ${mood === 'Bullish' ? 'text-up' : mood === 'Bearish' ? 'text-down' : ''}`}>{mood ?? DASH}</div></div>
      <div className="whitespace-nowrap"><div className="flex items-center gap-1.5"><DataTag /><span className="text-dim">{m?.status.source ?? 'No source'}</span></div><div className="text-xs text-dim">{m?.status.session.label} · price {time(m?.status.ts)} IST</div></div>
      <div className="ml-auto flex flex-wrap items-center gap-3">
        {[1, 2].map((n) => <span key={n} title={f?.brokers[n]?.detail}><Light s={f?.brokers[n]?.status || 'GREY'} text={`WS ${n}`} /></span>)}
        <Light s={link === 'open' ? 'GREEN' : link === 'lost' ? 'RED' : 'YELLOW'} text={link === 'open' ? 'Server' : 'Reconnecting'} />
        <Tag kind="info">PAPER TRADING</Tag><Emergency />
      </div>
    </header>
  );
}

function Banners() {
  const f = useStore((s) => s.frame), link = useStore((s) => s.link), st = f?.market.status;
  const bar = (c: string, body: ReactNode, k: string) => <div key={k} role="status" className={`flex flex-wrap items-center gap-3 border-b px-3 py-1.5 ${c}`}>{body}</div>;
  return <>
    {link === 'lost' && bar('bg-down-fill text-white', 'The link to the server dropped. Prices on screen are old. Reconnecting.', 'l')}
    {f?.halt.active && bar('bg-down-fill text-white', <><b>Trading is stopped.</b> {f.halt.reason}. Exits still work.<button className="btn ml-auto" onClick={async () => { if (await confirm({ title: 'Resume paper trading?', body: 'New entries will be allowed again. If a daily limit is still exceeded, trading stops again at once.', action: 'Resume' })) act('resume', 'POST', { confirm: true }); }}>Resume trading</button></>, 'h')}
    {st && ['DOWN', 'DELAYED'].includes(st.label) && bar('bg-[#3b2d10] text-warn', <>Market data is {st.label === 'DOWN' ? 'unavailable' : 'delayed'}: {st.detail}. New entries are blocked.</>, 'd')}
    {st?.warning && bar('text-warn', st.warning, 'w')}
    {st && !st.session.calendar_ok && bar('text-warn', 'The NSE holiday calendar in this app has ended. Update backend/app/clock.py.', 'c')}
  </>;
}

export default function Shell({ children }: { children: ReactNode }) {
  const [state, setState] = useState<{ setup: boolean; signed_in: boolean } | null>(null), [down, setDown] = useState(false), [open, setOpen] = useState(false);
  const path = usePathname(), [w, setW] = useState('');
  const check = () => api('auth/state').then((s) => { setState(s); setDown(false); if (s.signed_in) connect(); }).catch(() => { setDown(true); setTimeout(check, 3000); });
  useEffect(() => { check(); }, []);
  useEffect(() => { setOpen(false); const read = () => setW(new URLSearchParams(location.search).get('w') || '1'); read(); const t = setInterval(read, 300); return () => clearInterval(t); }, [path]);
  if (!state) return <p className="p-6 text-dim">{down ? 'The terminal server is not reachable. Trying again.' : 'Loading'}</p>;
  if (!state.signed_in) return <Gate setup={state.setup} done={check} />;
  const active = (h: string) => { const [p, q] = h.split('?w='); return path === p && (!q || q === w); };
  return (
    <div className="flex min-h-screen flex-col">
      <Top menu={() => setOpen(!open)} /><Banners />
      <div className="flex min-h-0 flex-1">
        <nav className={`${open ? 'block' : 'hidden'} w-44 shrink-0 border-r bg-panel py-2 lg:block`}>
          {NAV.map(([h, t]) => <Link key={h} href={h} aria-current={active(h) ? 'page' : undefined} className={`mx-1.5 block rounded px-2.5 py-1.5 ${active(h) ? 'bg-raised font-medium text-ink' : 'text-dim hover:text-ink'}`}>{t}</Link>)}
          <button className="mx-1.5 mt-3 px-2.5 py-1.5 text-dim hover:text-ink" onClick={async () => { await act('auth/logout'); location.reload(); }}>Sign out</button>
        </nav>
        <main className="min-w-0 flex-1">{children}</main>
      </div>
      <Toasts /><Confirm />
    </div>
  );
}
