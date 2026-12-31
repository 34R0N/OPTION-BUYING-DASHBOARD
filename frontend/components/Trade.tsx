'use client';
import { useState } from 'react';
import { act, confirm, toast, useStore, type Row } from '@/lib/store';
import { DASH, inr, num, pnl, signed, stamp, time, tone } from '@/lib/fmt';
import { Empty, Field, Modal, Num, Panel, Select, Switch, Tabs, Tag, useApi } from './ui';
import { usePick } from './Market';

export type RuleT = { type: 'none' | 'pct' | 'points'; value: number };
export function RuleInput({ label, value, onChange }: { label: string; value: RuleT; onChange: (r: RuleT) => void }) {
  return <Field label={label}><div className="flex gap-1.5"><Select label={`${label} type`} value={value.type} options={[['none', 'Off'], ['pct', '% of premium'], ['points', 'Points']] as const} onChange={(type) => onChange({ ...value, type, value: type !== 'none' && !value.value ? 10 : value.value })} />
    {value.type !== 'none' && <Num label={`${label} value`} className="!w-20" min={0} step={0.5} value={value.value} onChange={(v) => onChange({ ...value, value: v })} />}</div></Field>;
}
export const strikeName = (n: number) => (n === 0 ? 'At the money' : `${Math.abs(n)} strike${Math.abs(n) > 1 ? 's' : ''} ${n > 0 ? 'out of' : 'in'} the money`);
export const offsets = [-5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5, 6, 8, 10].map((n) => [n, strikeName(n)] as const);
export const expiries = [[0, 'Nearest expiry'], [1, 'Next expiry'], [2, 'Third expiry'], [3, 'Fourth expiry']] as const;
export const ruleText = (r: RuleT) => (r.type === 'none' ? 'off' : r.type === 'pct' ? `${r.value}%` : `${r.value} pts`);
const HOOK: Row = { NOT_SET: ['GREY', 'No webhook URL'], UNTESTED: ['YELLOW', 'Not tested'], CONNECTED: ['GREEN', 'Reachable'], FAILED: ['RED', 'Failed'] };
export const hookLight = (s: string) => HOOK[s] ?? HOOK.NOT_SET;

export async function press(b: Row) {
  const { frame } = useStore.getState(), n = frame?.positions.length ?? 0, w = frame?.pending.length ?? 0;
  if (b.slot === 'EXIT_ALL' && !(await confirm({ title: 'Square off all paper trades?', body: `This closes ${n} open position${n === 1 ? '' : 's'} in both workspaces at current prices and cancels ${w} waiting order${w === 1 ? '' : 's'}.`, action: 'Square off all', danger: true }))) return;
  const r = await act(`buttons/${b.slot}/fire`, 'POST', { confirm: b.slot === 'EXIT_ALL', id: b.slot === 'EXIT_ALL' ? undefined : crypto.randomUUID?.() ?? String(Date.now()) });
  if (r && b.slot !== 'EXIT_ALL') toast(r.message, !r.ok); // Square-off reports through the audit feed
}
const STEP = 50; // NIFTY strike interval; the engine picks the strike itself from the loaded chain
export function FireButton({ b, big }: { b: Row; big?: boolean }) {
  const [busy, setBusy] = useState(false), lot = useStore((s) => s.frame?.market.lot), atm = useStore((s) => (s.frame?.market.spot ? Math.round(s.frame.market.spot.ltp / STEP) * STEP : 0)), exit = b.slot === 'EXIT_ALL', p = b.params;
  const c = exit ? 'bg-down-fill hover:bg-[#bf3f43]' : b.params.opt === 'CE' ? 'bg-up-fill hover:bg-[#19875e]' : 'bg-[#8a4a12] hover:bg-[#a05816]';
  return <button disabled={!b.enabled || busy} onClick={async () => { setBusy(true); await press(b); setBusy(false); }} className={`h-full w-full rounded-md text-left text-white ${c} ${big ? 'px-3 py-4' : 'px-2 py-2.5'}`}>
    <span className="block text-[15px] leading-tight font-semibold">{b.name}</span><span className="text-xs text-white/85">{!b.enabled ? 'Off' : exit ? 'All positions, both workspaces' : `${atm ? num(atm + p.strike_offset * STEP * (p.opt === 'CE' ? 1 : -1), 0) : strikeName(p.strike_offset)} ${p.opt}, ${lot ? `qty\u00a0${p.lots * lot}` : `${p.lots} lot${p.lots > 1 ? 's' : ''}`}`}</span></button>;
}
export function ButtonsPanel() {
  const { data } = useApi<Row[]>('buttons', ['buttons']), [edit, setEdit] = useState<Row | null>(null);
  return <Panel title="Execution" right={<button className="text-accent hover:underline" onClick={() => setEdit(data?.[0] ?? null)}>Customize</button>} body="p-2">
    <div className="grid grid-cols-3 gap-1.5">{data?.map((b) => <div key={b.slot} className={b.slot === 'EXIT_ALL' ? 'col-span-3' : ''}><FireButton b={b} /></div>)}</div>
    {edit && <ButtonEditor all={data!} b={edit} onPick={setEdit} onClose={() => setEdit(null)} />}</Panel>;
}
export function ButtonEditor({ b, all, onPick, onClose }: { b: Row; all?: Row[]; onPick?: (b: Row) => void; onClose: () => void }) {
  return <Modal title="Execution button" onClose={onClose}>{all && onPick && <div className="mb-3"><Tabs value={b.slot} onChange={(s) => onPick(all.find((x) => x.slot === s)!)} items={all.map((x) => [x.slot, x.name] as const)} /></div>}<EditorForm key={b.slot} b={b} onClose={onClose} /></Modal>;
}
function EditorForm({ b, onClose }: { b: Row; onClose: () => void }) {
  const [f, setF] = useState<Row>({ name: b.name, enabled: b.enabled, deliver: b.deliver, inbound: b.inbound, params: b.params }), [url, setUrl] = useState<string | null>(null), [hook, setHook] = useState('');
  const p = f.params, up = (x: Row) => setF({ ...f, params: { ...p, ...x } }), entry = b.slot !== 'EXIT_ALL';
  return (
    <form className="space-y-4" onSubmit={async (e) => {
      e.preventDefault();
      if (f.deliver && !b.deliver && !(await confirm({ title: 'Send a request to this address on every press?', body: 'The request is labelled PAPER, but this app cannot control what the other end does with it. If the address belongs to a bridge that places real orders, it may place one.\n\nUse only an address you know to be for paper trading or notifications.', action: 'Turn on delivery', danger: true }))) return;
      if (await act(`buttons/${b.slot}`, 'PUT', { ...f, url, params: entry ? p : null }, 'Button saved')) onClose();
    }}>
      <div className="grid gap-3 sm:grid-cols-2"><Field label="Button name"><input className="field" required maxLength={40} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field><div className="self-end pb-1.5"><Switch on={f.enabled} onChange={(v) => setF({ ...f, enabled: v })} label="Button is on" /></div></div>
      {entry && <div className="grid gap-3 border-t pt-3 sm:grid-cols-2">
        <Field label="Lots"><Num value={p.lots} min={1} max={200} onChange={(v) => up({ lots: Math.round(v) })} /></Field>
        <Field label="Workspace"><Select value={p.workspace} options={[[1, 'Workspace 1'], [2, 'Workspace 2']] as const} onChange={(v) => up({ workspace: v })} /></Field>
        <Field label="Order type"><Select value={p.order_type} options={[['MARKET', 'Market'], ['LIMIT', 'Limit']] as const} onChange={(v) => up({ order_type: v })} /></Field>
        {p.order_type === 'LIMIT' && <Field label="Limit, points below the ask"><Num value={p.limit_offset} min={0} step={0.05} onChange={(v) => up({ limit_offset: v })} /></Field>}
        <Field label="Strike"><Select value={p.strike_offset} options={offsets.filter(([n]) => (b.slot.endsWith('_ITM') ? n < 0 : b.slot.endsWith('_OTM') ? n > 0 : n === 0))} onChange={(v) => up({ strike_offset: v })} /></Field>
        <Field label="Expiry"><Select value={p.expiry_index} options={expiries} onChange={(v) => up({ expiry_index: v })} /></Field>
        <RuleInput label="Stop loss" value={p.sl} onChange={(v) => up({ sl: v })} /><RuleInput label="Target" value={p.target} onChange={(v) => up({ target: v })} /><RuleInput label="Trailing stop" value={p.trail} onChange={(v) => up({ trail: v })} />
      </div>}
      <div className="space-y-3 border-t pt-3">
        <Field label="Webhook URL to notify" hint="Stored encrypted. Called after the paper trade, never before it."><input className="field" type="url" placeholder={b.has_url ? `${b.url_hint} (saved)` : 'https://'} value={url ?? ''} onChange={(e) => setUrl(e.target.value)} /></Field>
        {b.has_url && <button type="button" className="text-accent hover:underline" onClick={() => { setUrl(''); setF({ ...f, deliver: false }); toast('The saved URL will be removed when you save'); }}>Remove the saved URL</button>}
        <div><Switch on={f.deliver} onChange={(v) => setF({ ...f, deliver: v })} label="Send a PAPER notification to this URL on each press" /></div>
        <div><Switch on={f.inbound} onChange={(v) => setF({ ...f, inbound: v })} label="Let an outside alert press this button" /></div>
        <div className="flex flex-wrap items-center gap-2"><button type="button" className="btn" onClick={async () => { const r = await act(`buttons/${b.slot}/inbound`, 'GET', undefined); if (r) setHook(r.url); }}>Show trigger address</button>
          {hook && <button type="button" className="btn" onClick={async () => { if (await confirm({ title: 'Replace the trigger address?', body: 'Alerts that use the current address will stop working.', action: 'Replace' })) { const r = await act(`buttons/${b.slot}/rotate`); if (r) setHook(r.url); } }}>Replace it</button>}</div>
        {hook && <p className="rounded bg-bg p-2 text-xs break-all">{hook}<span className="mt-1 block text-dim">Send a POST here. Anyone with this address can press the button, so keep it private.</span></p>}
      </div>
      <div className="flex justify-end gap-2 border-t pt-3"><button className="btn btn-main">Save button</button></div>
    </form>
  );
}

export function Ticket() {
  const { k, leg } = usePick(), lot = useStore((s) => s.frame?.market.lot) ?? 0;
  const [f, setF] = useState({ lots: 1, workspace: 1, order_type: 'MARKET' as 'MARKET' | 'LIMIT', limit_price: 0, sl: { type: 'pct', value: 15 } as RuleT, target: { type: 'pct', value: 30 } as RuleT, trail: { type: 'none', value: 0 } as RuleT }), [busy, setBusy] = useState(false);
  const px = f.order_type === 'LIMIT' && f.limit_price ? f.limit_price : leg?.ask ?? leg?.ltp;
  return <Panel title="Paper order ticket"><form className="grid grid-cols-2 gap-3" onSubmit={async (e) => {
    e.preventDefault(); if (!k) return; setBusy(true);
    const o = await act('orders', 'POST', { opt: k.opt, strike: k.strike, expiry: useStore.getState().frame?.market.expiry, ...f, limit_price: f.order_type === 'LIMIT' && f.limit_price ? f.limit_price : null });
    if (o) toast(o.status === 'FILLED' ? `${o.symbol} filled at ${num(o.fill_price)}` : o.reason, o.status === 'REJECTED'); setBusy(false);
  }}>
    <Field label="Lots"><Num value={f.lots} min={1} max={200} onChange={(v) => setF({ ...f, lots: Math.max(1, Math.round(v)) })} /></Field>
    <Field label="Workspace"><Select value={f.workspace} options={[[1, 'Workspace 1'], [2, 'Workspace 2']] as const} onChange={(v) => setF({ ...f, workspace: v })} /></Field>
    <Field label="Order type"><Select value={f.order_type} options={[['MARKET', 'Market'], ['LIMIT', 'Limit']] as const} onChange={(v) => setF({ ...f, order_type: v, limit_price: leg?.ltp ?? 0 })} /></Field>
    {f.order_type === 'LIMIT' ? <Field label="Limit price"><Num value={f.limit_price} min={0.05} step={0.05} onChange={(v) => setF({ ...f, limit_price: v })} /></Field> : <div />}
    <RuleInput label="Stop loss" value={f.sl} onChange={(v) => setF({ ...f, sl: v })} /><RuleInput label="Target" value={f.target} onChange={(v) => setF({ ...f, target: v })} /><RuleInput label="Trailing stop" value={f.trail} onChange={(v) => setF({ ...f, trail: v })} />
    <button disabled={busy || !leg?.ltp} className="btn btn-main col-span-2 py-2">{k ? `Paper buy ${num(k.strike, 0)} ${k.opt}` : 'Select a strike'}{px && lot ? `, about ${inr(px * lot * f.lots)}` : ''}</button></form></Panel>;
}

function Levels({ p, onClose }: { p: Row; onClose: () => void }) {
  const [f, setF] = useState<Row>({ sl: p.sl ?? '', target: p.target ?? '', trail: p.trail ?? '' }), [lots, setLots] = useState(1), n = p.qty / p.lot_size;
  const inp = (k: string, label: string) => <Field label={label}><input className="field" type="number" step="0.05" min="0" placeholder="Off" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>;
  return <Modal title={p.symbol} onClose={onClose}><form onSubmit={async (e) => { e.preventDefault(); const v = (k: string) => (f[k] === '' ? null : +f[k] || null); if (await act(`positions/${p.id}/levels`, 'POST', { sl: v('sl'), target: v('target'), trail: v('trail') }, 'Exit levels saved')) onClose(); }} className="space-y-3">
    <p className="text-dim">Entry {num(p.avg_entry)}, now {num(p.ltp)}. Levels are option premiums.</p><div className="grid grid-cols-3 gap-3">{inp('sl', 'Stop loss')}{inp('target', 'Target')}{inp('trail', 'Trail by, points')}</div><button className="btn btn-main">Save levels</button></form>
    {n > 1 && <div className="mt-4 flex items-end gap-2 border-t pt-4"><Field label={`Sell part of ${n} lots`}><Num value={lots} min={1} max={n} onChange={(v) => setLots(Math.round(v))} /></Field><button className="btn" onClick={async () => { if (await act(`positions/${p.id}/exit`, 'POST', { lots }, 'Partial exit filled')) onClose(); }}>Sell {lots} lot{lots > 1 ? 's' : ''}</button></div>}</Modal>;
}
export function Positions({ ws }: { ws?: number }) {
  const f = useStore((s) => s.frame), [edit, setEdit] = useState<Row | null>(null), rows = (f?.positions ?? []).filter((p) => !ws || p.workspace === ws), pend = (f?.pending ?? []).filter((p) => !ws || p.workspace === ws), today = f?.now.slice(0, 10) ?? '';
  return <Panel title="Active paper positions" right={!ws && <span className={`font-semibold ${tone(f?.account.unrealized)}`}>{pnl(f?.account.unrealized, 2)}</span>} body="max-h-[380px] overflow-auto">
    {!rows.length && !pend.length && <Empty>No open positions.</Empty>}
    {rows.map((p) => { const u = p.qty * (p.ltp - p.avg_entry); return <div key={p.id} className="border-b border-[#1c232a] px-3 py-2 last:border-0">
      <div className="flex justify-between gap-2"><span className="font-semibold">{p.symbol.replace('NIFTY ', '')}</span><span className={`font-semibold ${tone(u)}`}>{pnl(u, 2)}</span></div>
      <div className="flex justify-between gap-2 text-dim"><span>{p.qty} at {num(p.avg_entry)}, now {num(p.ltp)}</span><span className={tone(u)}>{signed((p.ltp / p.avg_entry - 1) * 100, 1)}%</span></div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-dim"><span>Stop {p.sl ? num(p.sl) : 'off'} · Target {p.target ? num(p.target) : 'off'}{p.trail ? ` · Trail ${num(p.trail)}` : ''}<br />{p.source_name}, WS {p.workspace}</span>
        <span className="flex gap-1.5">{p.expiry < today ? <button className="btn" onClick={async () => { const v = window.prompt(`This contract expired on ${p.expiry}. Enter that day's official NIFTY closing value.`); if (v) act(`positions/${p.id}/settle`, 'POST', { index_close: +v }, 'Settled'); }}>Settle</button> : <><button className="btn" onClick={() => setEdit(p)}>Edit</button><button className="btn" onClick={() => act(`positions/${p.id}/exit`, 'POST', {}, 'Position closed')}>Exit</button></>}</span></div></div>; })}
    {pend.map((o) => <div key={o.id} className="flex items-center justify-between gap-2 border-b border-[#1c232a] px-3 py-2"><div><span className="font-semibold">{o.symbol.replace('NIFTY ', '')}</span><div className="text-dim">Waiting: {o.qty} at {num(o.limit_price)} or lower</div></div><button className="btn" onClick={() => act(`orders/${o.id}/cancel`, 'POST', {}, 'Order cancelled')}>Cancel</button></div>)}
    {edit && <Levels p={edit} onClose={() => setEdit(null)} />}</Panel>;
}

export function TradeDetail({ id, onClose }: { id: number; onClose: () => void }) {
  const { data } = useApi(`trades/${id}`), t = data?.trade;
  return <Modal title={t?.symbol ?? 'Trade'} onClose={onClose} wide>{t && <div className="space-y-4">
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">{[['Generated by', t.source_name], ['Workspace', t.workspace], ['Data', t.kind === 'SIM' ? 'Simulated' : t.data_source], ['Exit', t.exit_reason ?? 'Open'], ['Entry', num(t.avg_entry)], ['Exit price', num(t.avg_exit)], ['Before costs', pnl(t.gross, 2)], ['Net after costs', pnl(t.net, 2)]].map(([k, v]) => <div key={k}><div className="text-xs text-dim">{k}</div><div className="font-semibold">{v}</div></div>)}</div>
    {t.stale_exit && <p className="text-warn">This trade was closed by an emergency square-off at the last known price, not a live one.</p>}
    <div className="overflow-x-auto"><table className="grid-table"><thead><tr>{['Time', 'Side', 'Qty', 'Price', 'Brokerage', 'STT', 'Exchange', 'SEBI', 'Stamp', 'GST', 'Total cost'].map((h, i) => <th key={h} className={i > 1 ? '!text-right' : ''}>{h}</th>)}</tr></thead><tbody>{data.fills.map((f: Row) => <tr key={f.id}><td>{stamp(f.ts)}</td><td>{f.side}</td><td className="n">{f.qty}</td><td className="n">{num(f.price)}</td>{['brokerage', 'stt', 'exchange', 'sebi', 'stamp', 'gst', 'total'].map((k) => <td key={k} className="n">{num(f.breakdown[k])}</td>)}</tr>)}</tbody></table></div>
    {data.signal && <div><h3 className="font-semibold">Signal inputs at entry</h3><p className="text-dim">{Object.entries(data.signal.features).filter(([, v]) => v != null).map(([k, v]) => `${k} ${v}`).join(' · ')}</p></div>}</div>}</Modal>;
}
export function TradeTable({ rows, onOpen }: { rows: Row[]; onOpen: (id: number) => void }) {
  if (!rows.length) return <Empty>No paper trades yet.</Empty>;
  return <table className="grid-table"><thead><tr>{['Opened', 'Contract', 'Generated by', 'WS', 'Data'].map((h) => <th key={h}>{h}</th>)}{['Qty', 'Entry', 'Exit', 'Costs', 'Net P&L'].map((h) => <th key={h} className="!text-right">{h}</th>)}<th>Result</th></tr></thead><tbody>
    {rows.map((p) => <tr key={p.id}><td>{stamp(p.opened_at)}</td><td><button className="font-medium text-accent hover:underline" onClick={() => onOpen(p.id)}>{p.symbol}</button></td><td>{p.source_name}</td><td>{p.workspace}</td><td>{p.kind === 'SIM' ? <Tag kind="warn">Simulated</Tag> : p.data_source}</td><td className="n">{p.initial_qty}</td><td className="n">{num(p.avg_entry)}</td><td className="n">{num(p.avg_exit)}</td><td className="n">{num(p.charges)}</td><td className={`n font-semibold ${tone(p.net)}`}>{p.status === 'OPEN' && p.qty === p.initial_qty ? DASH : pnl(p.net, 2)}</td><td>{p.status === 'OPEN' ? 'Open' : p.exit_reason}{p.stale_exit && <span className="text-warn"> (stale price)</span>}</td></tr>)}</tbody></table>;
}
const st = (s: string) => <Tag kind={/FILLED|EXEC|OK|DONE/.test(s) ? 'up' : /REJ|FAIL/.test(s) ? 'down' : /PEND|DUP|RUN|QUEUE/.test(s) ? 'warn' : 'plain'}>{s[0] + s.slice(1).toLowerCase()}</Tag>;
export function OrderTable({ rows }: { rows: Row[] }) {
  if (!rows.length) return <Empty>No orders yet.</Empty>;
  return <table className="grid-table"><thead><tr><th>Time</th><th>Side</th><th>Contract</th><th className="!text-right">Qty</th><th>Type</th><th className="!text-right">Fill</th><th className="!text-right">Slippage</th><th>Status</th><th>Generated by</th><th>Note</th></tr></thead><tbody>{rows.map((o) => <tr key={o.id}><td>{stamp(o.ts)}</td><td className={o.side === 'BUY' ? 'text-up' : 'text-down'}>{o.side}</td><td>{o.symbol || o.opt}</td><td className="n">{o.qty || DASH}</td><td>{o.order_type === 'LIMIT' ? `Limit ${num(o.limit_price)}` : 'Market'}</td><td className="n">{num(o.fill_price)}</td><td className="n">{num(o.slippage)}</td><td>{st(o.status)}</td><td>{o.source_name}, WS {o.workspace}</td><td className="wrap">{o.reason}</td></tr>)}</tbody></table>;
}
export function HookTable({ rows }: { rows: Row[] }) {
  if (!rows.length) return <Empty>Nothing yet.</Empty>;
  return <table className="grid-table"><thead><tr><th>Time</th><th>Button</th><th>Direction</th><th>Status</th><th className="!text-right">Time taken</th><th>Response</th></tr></thead><tbody>{rows.map((h) => <tr key={h.id}><td>{stamp(h.ts)}</td><td>{h.slot === 'EXIT_ALL' ? 'SQUARE OFF ALL' : h.slot.replaceAll('_', ' ')}</td><td>{{ UI: 'Pressed here', IN: 'Outside alert', OUT: 'Sent out' }[h.direction as string]}</td><td>{st(h.status)}</td><td className="n">{h.latency_ms == null ? DASH : `${h.latency_ms} ms`}</td><td className="wrap">{h.http_status ? `HTTP ${h.http_status}. ` : ''}{h.message}</td></tr>)}</tbody></table>;
}
export function SignalList() {
  const { data } = useApi<Row[]>('logs/signals?limit=12', ['signals']), run = Object.keys(useStore((s) => s.frame?.strategies) ?? {}).length;
  return <Panel title="Strategy signals" right={<span className="text-xs">{run} running</span>} body="max-h-56 overflow-auto">{!data?.length ? <Empty>{run ? 'No signals yet.' : 'No strategy is on.'}</Empty> : data.map((s) => <div key={s.id} className="border-b border-[#1c232a] px-3 py-1.5 last:border-0"><div className="flex justify-between gap-2"><span className="font-medium">{s.strategy}</span><span className="text-xs text-dim">{time(s.ts)}</span></div><div className="flex items-center gap-2 text-dim">{s.action.replace('_', ' ')} {st(s.decision)}</div>{s.reason && <div className="text-xs text-dim">{s.reason}</div>}</div>)}</Panel>;
}
const TABS = [['trades', 'Trade history'], ['orders', 'Order log'], ['webhooks', 'Webhook log'], ['llm', 'LLM log'], ['audit', 'Audit log']] as const;
export function Logs({ height = '260px' }: { height?: string }) {
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('trades'), [open, setOpen] = useState<number | null>(null);
  const path = tab === 'trades' ? 'trades?limit=60' : tab === 'llm' ? 'llm/analyses?limit=40' : `logs/${tab}?limit=80`, { data, error } = useApi<Row[]>(path, [tab === 'trades' ? 'orders' : tab]);
  const [shown, setShown] = useState<{ tab: string; rows: Row[] }>({ tab: '', rows: [] });
  if (data && (shown.rows !== data) && (!data.length || fits(tab, data[0]))) setShown({ tab, rows: data });
  const rows = shown.tab === tab ? shown.rows : null;
  return <Panel title={<Tabs value={tab} onChange={setTab} items={TABS} />} body="overflow-auto"><div style={{ height }}>
    {error ? <p className="p-3 text-down">{error}</p> : !rows ? <Empty>Loading</Empty> : tab === 'trades' ? <TradeTable rows={rows} onOpen={setOpen} /> : tab === 'orders' ? <OrderTable rows={rows} /> : tab === 'webhooks' ? <HookTable rows={rows} /> : !rows.length ? <Empty>Nothing yet.</Empty> : tab === 'llm' ?
      <table className="grid-table"><thead><tr><th>Time</th><th>Mode</th><th>Status</th><th>Bias</th><th>Models</th><th>Note</th></tr></thead><tbody>{rows.map((a) => <tr key={a.id}><td>{stamp(a.ts)}</td><td>{a.mode}</td><td>{st(a.status)}</td><td>{(a.consensus ?? a.results.find((r: Row) => r.analysis)?.analysis)?.bias ?? DASH}</td><td>{a.results.map((r: Row) => r.model).join(', ') || a.model_ids.length}</td><td className="wrap">{a.error}</td></tr>)}</tbody></table> :
      <table className="grid-table"><thead><tr><th>Time</th><th>Area</th><th>Event</th></tr></thead><tbody>{rows.map((a) => <tr key={a.id}><td>{stamp(a.ts)}</td><td>{a.category}</td><td className={`wrap ${a.level === 'error' ? 'text-down' : a.level === 'warn' ? 'text-warn' : ''}`}>{a.message}</td></tr>)}</tbody></table>}</div>
    {open && <TradeDetail id={open} onClose={() => setOpen(null)} />}</Panel>;
}
const fits = (t: string, r: Row) => (({ trades: 'avg_entry', orders: 'order_type', webhooks: 'slot', llm: 'model_ids', audit: 'category' }) as Row)[t] in r;
