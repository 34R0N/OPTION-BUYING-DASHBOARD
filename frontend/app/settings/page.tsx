'use client';
import { useState } from 'react';
import { DataTag } from '@/components/Shell';
import { Failed, Field, Num, Page, Panel, useApi } from '@/components/ui';
import { act, confirm, useStore, type Row } from '@/lib/store';
import { inr } from '@/lib/fmt';

const COSTS = [['brokerage_per_order', 'Brokerage per order, ₹'], ['stt_sell_pct', 'STT on sale, % of premium'], ['stt_exercise_pct', 'STT on exercise, % of intrinsic value'], ['exchange_pct', 'NSE charge with IPFT, %'], ['sebi_pct', 'SEBI fee, %'], ['stamp_buy_pct', 'Stamp duty on purchase, %'], ['gst_pct', 'GST on brokerage and fees, %'], ['slippage_pct', 'Slippage per fill, % of premium']];
function Costs({ s, reload }: { s: Row; reload: () => void }) {
  const [f, setF] = useState(s);
  return <Panel title="Trading costs"><form className="space-y-3" onSubmit={async (e) => { e.preventDefault(); await act('settings/costs', 'PUT', f, 'Costs saved'); reload(); }}><p className="text-dim">The starting values are the NSE index option rates in force since 1 April 2026, with ₹20 brokerage. Match them to your broker&apos;s tariff.</p><div className="grid gap-3 sm:grid-cols-2">{COSTS.map(([k, l]) => <Field key={k} label={l}><Num value={f[k]} min={0} step={0.00001} onChange={(v) => setF({ ...f, [k]: v })} /></Field>)}</div><button className="btn btn-main">Save costs</button></form></Panel>;
}
function Capital({ kind, a, reload }: { kind: 'SIM' | 'MARKET'; a: Row; reload: () => void }) {
  const [v, setV] = useState(a.capital), name = kind === 'SIM' ? 'Simulated practice' : 'Market data';
  return <div className="flex flex-wrap items-end gap-2"><Field label={`${name} account, starting capital ₹`} className="flex-1"><Num value={v} min={1000} step={1000} onChange={setV} /></Field><button className="btn" onClick={async () => { if (await confirm({ title: `Start a new ${name.toLowerCase()} account?`, body: `It begins with ${inr(v)}. Earlier trades stay in the database but leave the dashboard and reports.`, action: 'Start new account', danger: true }) && await act('account/reset', 'POST', { kind, capital: v, confirm: true }, 'New paper account started')) reload(); }}>Start new account</button></div>;
}
export default function Settings() {
  const { data, error, load } = useApi('settings'), st = useStore((s) => s.frame?.market.status), sys = useStore((s) => s.frame?.system), br = useStore((s) => s.frame?.brokers), [pw, setPw] = useState({ current: '', password: '' });
  const pick = (source: string, t: string) => act('market/source', 'POST', { source }, `Market data now comes from ${t}`);
  return <Page title="Settings"><Failed error={error} /><div className="grid items-start gap-3 xl:grid-cols-2"><div className="space-y-3">
    <Panel title="Market data source" right={<DataTag />}><div className="space-y-3"><p className="text-dim">{st?.detail} The app never swaps a failed broker feed for simulated prices.</p><div className="flex flex-wrap gap-2">{([['sim', 'Simulator'], ['ws1', 'Workspace 1 broker'], ['ws2', 'Workspace 2 broker']] as const).map(([k, t]) => <button key={k} className={`btn ${st?.source_key === k ? 'btn-main' : ''}`} disabled={k !== 'sim' && br?.[k[2]]?.status === 'GREY'} onClick={() => pick(k, t)}>{t}</button>)}</div>{st?.kind === 'MARKET' && <p className="text-dim">Transport: {st.transport}. {st.error}</p>}</div></Panel>
    <Panel title="Paper capital">{data && <div className="space-y-3" key={JSON.stringify(data.account)}><Capital kind="SIM" a={data.account.SIM} reload={load} /><Capital kind="MARKET" a={data.account.MARKET} reload={load} /></div>}</Panel>
    <Panel title="Live trading"><p><b className="font-semibold">Not available.</b> <span className="text-dim">This version has no code that sends an order to a broker. Connecting a broker, turning on a strategy or running an LLM cannot change that.</span></p></Panel>
    <Panel title="Password"><form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => { e.preventDefault(); if (await act('password', 'POST', pw, 'Password changed. Other sessions are signed out')) setPw({ current: '', password: '' }); }}><Field label="Current password"><input className="field" type="password" autoComplete="current-password" required value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} /></Field><Field label="New password"><input className="field" type="password" autoComplete="new-password" minLength={8} required value={pw.password} onChange={(e) => setPw({ ...pw, password: e.target.value })} /></Field><button className="btn justify-self-start">Change password</button></form></Panel></div>
    <div className="space-y-3">{data && <Costs key={JSON.stringify(data.costs)} s={data.costs} reload={load} />}<Panel title="System"><p>Redis: {({ ok: 'connected', off: 'not used in this setup', down: 'not reachable, reconnecting', connecting: 'connecting' } as Row)[sys?.redis] ?? sys?.redis}</p></Panel></div></div></Page>;
}
