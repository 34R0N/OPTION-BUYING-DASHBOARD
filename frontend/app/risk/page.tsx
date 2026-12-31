'use client';
import { useState } from 'react';
import { press } from '@/components/Trade';
import { Failed, Field, Num, Page, Panel, Switch, useApi } from '@/components/ui';
import { act, useStore, type Row } from '@/lib/store';
import { inr } from '@/lib/fmt';

function Meter({ t, v, max, f = String }: { t: string; v: number; max: number; f?: (n: number) => string }) {
  const p = Math.min(100, Math.max(0, (v / max) * 100));
  return <div><div className="flex justify-between gap-2"><span className="text-dim">{t}</span><span className="font-medium">{f(v)} of {f(max)}</span></div><div className="mt-1 h-1.5 rounded bg-raised" role="meter" aria-label={t} aria-valuenow={v} aria-valuemin={0} aria-valuemax={max}><div className={`h-full rounded ${p >= 100 ? 'bg-down' : p >= 75 ? 'bg-warn' : 'bg-accent'}`} style={{ width: `${p}%` }} /></div></div>;
}
function Form({ s, reload }: { s: Row; reload: () => void }) {
  const [f, setF] = useState(s), n = (k: string, label: string, hint?: string) => <Field label={label} hint={hint}><Num value={f[k]} min={1} onChange={(v) => setF({ ...f, [k]: v })} /></Field>;
  return <Panel title="Limits"><form className="space-y-4" onSubmit={async (e) => { e.preventDefault(); await act('settings/risk', 'PUT', f, 'Risk limits saved'); reload(); }}><div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{n('max_daily_loss', 'Daily loss limit, ₹', 'Counts open losses and costs')}{n('max_loss_per_trade', 'Loss limit per trade, ₹', 'Distance to the stop plus costs')}{n('max_exposure_pct', 'Capital in use, at most %')}{n('max_open_positions', 'Open positions, at most')}{n('max_daily_trades', 'Trades a day, at most')}{n('max_consecutive_losses', 'Losses in a row before stopping')}<Field label="Daily square-off time, IST"><input className="field" type="time" min="09:15" max="15:29" value={f.square_off_time} onChange={(e) => setF({ ...f, square_off_time: e.target.value })} /></Field></div>
    <div className="flex flex-col gap-2"><Switch on={f.square_off_enabled} onChange={(v) => setF({ ...f, square_off_enabled: v })} label="Close everything at the square-off time (market data only)" /><Switch on={f.square_off_on_halt} onChange={(v) => setF({ ...f, square_off_on_halt: v })} label="Close open positions when a limit stops trading" /></div><button className="btn btn-main">Save limits</button></form></Panel>;
}
export default function Risk() {
  const { data, error, load } = useApi('settings'), a = useStore((s) => s.frame?.account), r = useStore((s) => s.frame?.risk), h = useStore((s) => s.frame?.halt);
  return <Page title="Risk management" note="Every entry from every button, webhook, strategy and ticket is checked against these limits. Exits are never blocked."><Failed error={error} />
    <div className="grid items-start gap-3 xl:grid-cols-[minmax(0,1fr)_360px]">{data && <Form s={data.risk} reload={load} />}<div className="space-y-3">
      <Panel title="Today" right={<span className={h?.active ? 'text-down' : 'text-up'}>{h?.active ? 'Trading stopped' : 'Trading allowed'}</span>}>{a && r && <div className="space-y-3"><Meter t="Daily loss" v={Math.max(0, -a.day_pnl)} max={r.max_daily_loss} f={inr} /><Meter t="Capital in use" v={a.used} max={(a.equity * r.max_exposure_pct) / 100} f={inr} /><Meter t="Open positions" v={a.open} max={r.max_open_positions} /><Meter t="Trades" v={a.trades_today} max={r.max_daily_trades} /><Meter t="Losses in a row" v={a.loss_streak} max={r.max_consecutive_losses} /></div>}</Panel>
      <Panel title="Closing everything"><div className="space-y-3"><p><b className="font-semibold">Square off all</b> closes positions in both workspaces at current prices. It leaves trading on, and reports any position that has no fresh price.</p><button className="btn btn-danger" onClick={() => press({ slot: 'EXIT_ALL' })}>Square off all</button><p><b className="font-semibold">Emergency stop</b>, at the top right of every page, is the emergency path. It stops trading first, then closes everything, using the last known price where there is no fresh one. Trading stays stopped until you resume it.</p></div></Panel></div></div></Page>;
}
