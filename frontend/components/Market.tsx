'use client';
import Link from 'next/link';
import { useEffect, useRef } from 'react';
import { useStore, act, type ChainRow, type Leg, type Row } from '@/lib/store';
import { DASH, compact, day, num, signed, time, tone } from '@/lib/fmt';
import { DataTag } from './Shell';
import { Empty, Panel, Select, Tag, useApi } from './ui';

export function ExpiryPick() {
  const m = useStore((s) => s.frame?.market);
  if (!m?.expiry) return null;
  return <Select label="Expiry" className="!w-auto" value={m.expiry} options={m.expiries.map((e) => [e, day(e)] as const)} onChange={(e) => act('market/expiry', 'POST', { expiry: e })} />;
}

const F = { oi: 'OI', oi_chg: 'OI change', volume: 'Volume', iv: 'IV %', delta: 'Delta', bid: 'Bid', ltp: 'LTP', ask: 'Ask' } as const;
type K = keyof typeof F;
const show = (k: K, v: number | null | undefined) => (k === 'oi' || k === 'volume' || k === 'oi_chg' ? compact(v) : k === 'delta' ? num(v) : num(v));

export function ChainTable({ rows, full, max }: { rows: ChainRow[]; full?: boolean; max?: string }) {
  const st = useStore((s) => s.frame?.market.stats), spot = useStore((s) => s.frame?.market.spot?.ltp) ?? 0, pick = useStore((s) => s.pick);
  const cols: K[] = full ? ['oi', 'oi_chg', 'volume', 'iv', 'delta', 'bid', 'ask', 'ltp'] : ['oi', 'oi_chg', 'ltp'];
  const top = Math.max(1, ...rows.flatMap((r) => [r.ce?.oi ?? 0, r.pe?.oi ?? 0]));
  const cell = (r: ChainRow, opt: 'CE' | 'PE', k: K) => {
    const l = (opt === 'CE' ? r.ce : r.pe) as Leg | null, v = l?.[k], itm = opt === 'CE' ? r.strike < spot : r.strike > spot, on = pick?.strike === r.strike && pick.opt === opt;
    const bg = k === 'oi' && v ? { backgroundImage: `linear-gradient(${opt === 'CE' ? '#5b2a2f,#5b2a2f' : '#164434,#164434'})`, backgroundSize: `${((v as number) / top) * 100}% 60%`, backgroundRepeat: 'no-repeat', backgroundPosition: opt === 'CE' ? 'right center' : 'left center' } : undefined;
    return <td key={opt + k} style={bg} className={`n ${itm ? 'bg-[#171d22]' : ''} ${k === 'oi_chg' ? tone(v as number) : ''}`}>
      {k === 'ltp' ? <button disabled={!l?.ltp} aria-label={`Select ${r.strike} ${opt}`} onClick={() => useStore.setState({ pick: { strike: r.strike, opt } })} className={`rounded px-1.5 font-semibold ${on ? 'bg-accent-fill text-white' : 'hover:bg-hover'}`}>{show(k, v as number)}</button> : show(k, v as number)}</td>;
  };
  const box = useRef<HTMLDivElement>(null), has = rows.length > 0;
  useEffect(() => { const r = box.current?.querySelector<HTMLElement>('[data-atm]'); if (full && r) box.current!.scrollTop = r.offsetTop - box.current!.clientHeight / 2; }, [has, full]);
  if (!rows.length) return <Empty>No option chain from the data source yet.</Empty>;
  return (
    <div ref={box} className="overflow-auto" style={{ maxHeight: max }}>
      <table className={`grid-table ${full ? '[&_td]:!px-1.5 [&_th]:!px-1.5 [&_td]:!text-[12px]' : '[&_td]:!px-2 [&_th]:!px-2'}`}>
        <thead><tr>{cols.map((k) => <th key={k} className="!text-right">{F[k]}</th>)}<th className="!text-center">Strike</th>{[...cols].reverse().map((k) => <th key={k} className="!text-right">{F[k]}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r.strike} data-atm={r.strike === st?.atm || undefined} className={r.strike === st?.atm ? 'outline outline-accent/60' : ''}>{cols.map((k) => cell(r, 'CE', k))}<td className="!text-center font-semibold">{num(r.strike, 0)}{r.strike === st?.atm && <span className="ml-1 text-xs font-normal text-accent">ATM</span>}</td>{[...cols].reverse().map((k) => cell(r, 'PE', k))}</tr>)}</tbody>
      </table>
    </div>
  );
}
export function ChainPanel({ height = '320px' }: { height?: string }) {
  const m = useStore((s) => s.frame?.market), rows = m?.chain?.rows ?? [], i = rows.findIndex((r) => r.strike === m?.stats.atm);
  return <Panel title={<span className="flex items-center gap-2">Option chain <DataTag /></span>} body="" right={<><span className="text-xs">Calls left, puts right · {time(m?.chain?.ts)}</span><ExpiryPick /></>}><ChainTable rows={i < 0 ? rows : rows.slice(Math.max(0, i - 6), i + 7)} max={height} /></Panel>;
}

export function usePick() {
  const m = useStore((s) => s.frame?.market), pick = useStore((s) => s.pick), k = pick ?? (m?.stats.atm ? { strike: m.stats.atm, opt: 'CE' as const } : null);
  const row = m?.chain?.rows.find((r) => r.strike === k?.strike);
  return { k, leg: k && row ? (k.opt === 'CE' ? row.ce : row.pe) : null };
}
const Cell = ({ t, v, c = '' }: { t: string; v: string; c?: string }) => <div><div className="text-xs text-dim">{t}</div><div className={`font-semibold ${c}`}>{v}</div></div>;
export function Greeks() {
  const { k, leg } = usePick();
  return <Panel title={k ? `${num(k.strike, 0)} ${k.opt}` : 'Selected strike'} right={leg?.computed && <span className="text-xs">Greeks computed here</span>}>
    <div className="grid grid-cols-4 gap-x-3 gap-y-2"><Cell t="Premium" v={num(leg?.ltp)} /><Cell t="Bid" v={num(leg?.bid)} /><Cell t="Ask" v={num(leg?.ask)} /><Cell t="IV" v={leg?.iv == null ? DASH : num(leg.iv) + '%'} />
      <Cell t="Delta" v={num(leg?.delta, 3)} /><Cell t="Gamma" v={num(leg?.gamma, 5)} /><Cell t="Theta" v={num(leg?.theta)} /><Cell t="Vega" v={num(leg?.vega)} /></div></Panel>;
}
export function MarketStats() {
  const m = useStore((s) => s.frame?.market), s = m?.stats ?? {};
  const items: [string, string, string?][] = [['ATM strike', num(s.atm, 0)], ['PCR (OI)', num(s.pcr)], ['ATM IV', s.atm_iv == null ? DASH : num(s.atm_iv) + '%'], ['Max pain', num(s.max_pain, 0)], ['Call OI', compact(s.ce_oi)], ['Put OI', compact(s.pe_oi)],
    ['Call OI change', compact(s.ce_oi_chg), tone(s.ce_oi_chg)], ['Put OI change', compact(s.pe_oi_chg), tone(s.pe_oi_chg)], ['Call volume', compact(s.ce_vol)], ['Put volume', compact(s.pe_vol)], ['Highest call OI', num(s.call_wall, 0)], ['Highest put OI', num(s.put_wall, 0)]];
  return <div className="panel grid grid-cols-[repeat(auto-fit,minmax(96px,1fr))] gap-x-4 gap-y-2 px-3 py-2">{items.map(([t, v, c]) => <Cell key={t} t={t} v={v} c={c} />)}</div>;
}
export function Depth() {
  const f = useStore((s) => s.frame?.market.fut), d = f?.depth, max = Math.max(1, ...(d ? [...d.bids, ...d.asks].map((x) => x[1]) : []));
  return <Panel title="Futures depth" right={<span className="text-xs">{f?.symbol}</span>} body="p-2">{!d?.bids.length ? <Empty>This source sends no market depth.</Empty> : <div className="grid grid-cols-2 gap-2">{(['bids', 'asks'] as const).map((s) => <div key={s}>
    <div className="flex justify-between px-1.5 text-xs text-dim"><span>{s === 'bids' ? 'Bid' : 'Ask'}</span><span>Qty</span></div>
    {d[s].map((x, i) => <div key={i} className="flex justify-between px-1.5 py-0.5" style={{ backgroundImage: `linear-gradient(${s === 'bids' ? '#164434,#164434' : '#5b2a2f,#5b2a2f'})`, backgroundSize: `${(x[1] / max) * 100}% 100%`, backgroundRepeat: 'no-repeat' }}><span>{num(x[0])}</span><span>{num(x[1], 0)}</span></div>)}</div>)}</div>}</Panel>;
}

const word: Row = { bull: 'Bullish', bear: 'Bearish', none: 'None' }, wt = (v?: string) => (v === 'bull' ? 'text-up' : v === 'bear' ? 'text-down' : '');
export function AnalysisPanel() {
  const { data, error } = useApi('analysis?tf=5', [], 6000), f = data?.features;
  if (!f) return <Panel title="Market analysis"><Empty>{error ? `Analysis did not load: ${error}` : 'Waiting for candles.'}</Empty></Panel>;
  const p = f.price, vs = (x: number | null) => (x == null ? DASH : `${num(x)} (${p > x ? 'price above' : 'price below'})`);
  const rows: [string, string, string?][] = [['EMA 9 / 21', f.ema9 == null || f.ema21 == null ? DASH : `${num(f.ema9)} / ${num(f.ema21)}`, f.ema9 > f.ema21 ? 'text-up' : 'text-down'], ['VWAP', vs(f.vwap)], ['RSI 14', num(f.rsi, 1)], ['Volume vs average', f.volume_ratio == null ? DASH : num(f.volume_ratio) + '×'],
    ['Structure trend', word[f.trend] ?? DASH, wt(f.trend)], ['Last break', data.events.at(-1) ? `${data.events.at(-1).type} ${word[data.events.at(-1).dir].toLowerCase()} at ${num(data.events.at(-1).level)}` : DASH, wt(data.events.at(-1)?.dir)],
    ['Liquidity sweep', word[f.sweep] ?? DASH, wt(f.sweep)], ['Open fair value gaps', String(data.fvgs.length)], ['In order block', word[f.order_block] ?? DASH, wt(f.order_block)], ['Support', data.levels.support.map((l: Row) => num(l.level, 0)).join(', ') || DASH], ['Resistance', data.levels.resistance.map((l: Row) => num(l.level, 0)).join(', ') || DASH]];
  return <Panel title="Market analysis" right={<span className="text-xs">5 min candles</span>} body="px-3 py-1"><dl>{rows.map(([t, v, c]) => <div key={t} className="flex justify-between gap-3 border-b border-[#1c232a] py-1 last:border-0"><dt className="text-dim">{t}</dt><dd className={`text-right font-medium ${c ?? ''}`}>{v}</dd></div>)}</dl></Panel>;
}

export const biasTag = (b?: string) => <Tag kind={b === 'bullish' ? 'up' : b === 'bearish' ? 'down' : 'plain'}>{b ? b[0].toUpperCase() + b.slice(1) : 'No view'}</Tag>;
export function Plan({ a }: { a: Row }) {
  return a.action === 'NO_TRADE' ? <p className="text-dim">No trade recommended.</p> : <div className="grid grid-cols-[repeat(auto-fit,minmax(74px,1fr))] gap-2"><Cell t="Buy" v={`${num(a.strike, 0)} ${a.action.slice(4)}`} /><Cell t="Entry" v={num(a.entry)} /><Cell t="Stop" v={num(a.stop_loss)} /><Cell t="Target" v={num(a.target)} /><Cell t="Risk/reward" v={a.risk_reward == null ? DASH : `1 : ${num(a.risk_reward)}`} /></div>;
}
export function ConsensusPanel() {
  const { data } = useApi<Row[]>('llm/analyses?limit=1', ['llm']), kind = useStore((s) => s.frame?.market.status.kind), a = data?.[0];
  const v = a?.consensus ?? a?.results.find((r: Row) => r.analysis)?.analysis;
  return (
    <Panel title="LLM consensus" right={<Link href="/llm/" className="text-accent hover:underline">Open LLM Management</Link>}>
      {!a ? <Empty>No analysis yet. Add a model, then run one.</Empty> : a.status === 'QUEUED' || a.status === 'RUNNING' ? <Empty>{a.model_ids.length} model{a.model_ids.length > 1 ? 's are' : ' is'} analysing the market.</Empty> : !v ? <p className="text-down">{a.error}</p> : (
        <div className="space-y-2"><div className="flex flex-wrap items-center gap-2">{biasTag(v.bias)}<span>{num(v.confidence, 0)}% confidence</span>{a.consensus && <span className="text-dim">Models: {v.votes.bullish} bullish, {v.votes.bearish} bearish, {v.votes.neutral} neutral</span>}<span className="ml-auto text-xs text-dim">{a.kind === 'SIM' ? 'On simulated data · ' : ''}{time(a.finished_at)}</span></div>
          {a.kind !== kind && <p className="text-warn">This analysis used a different data source from the one now active.</p>}
          <Plan a={v} /><p className="line-clamp-4 text-dim">{v.reasoning}</p></div>)}
    </Panel>
  );
}
