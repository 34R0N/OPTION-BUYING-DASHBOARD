'use client';
import Link from 'next/link';
import { useState } from 'react';
import { OrderTable, Positions, TradeDetail, TradeTable } from '@/components/Trade';
import { Empty, Failed, Light, Page, Panel, Tabs, Tag, useApi } from '@/components/ui';
import { useStore, type Row } from '@/lib/store';
import { DASH, inr, num, pnl, stamp, tone } from '@/lib/fmt';

const Stat = ({ t, v, c = '' }: { t: string; v: string; c?: string }) => <div><div className="text-xs text-dim">{t}</div><div className={`text-[15px] font-semibold ${c}`}>{v}</div></div>;
const T1 = [['positions', 'Positions'], ['active', 'Active orders'], ['orders', 'Order history'], ['holdings', 'Holdings']] as const, T2 = [['open', 'Open'], ['trades', 'Trades'], ['orders', 'Orders']] as const;
const LIVE = /OPEN|PENDING|TRANSIT|TRIGGER/i;

function Window({ w }: { w: Row }) {
  const a = w.account, n = w.workspace, [t, setT] = useState<(typeof T1)[number][0]>('positions'), [p, setP] = useState<(typeof T2)[number][0]>('open'), [open, setOpen] = useState<number | null>(null);
  const live = useStore((s) => s.frame?.account.workspaces?.[n]) ?? w.paper, st = useStore((s) => s.frame?.brokers[n]) ?? w;
  const key = t === 'active' ? 'orders' : t, rows: Row[] | null = a ? (t === 'active' ? a.orders?.filter((o: Row) => LIVE.test(o.status)) ?? null : a[key]) : null, cols = key === 'orders' ? ['ts', 'symbol', 'side', 'qty', 'type', 'price', 'status'] : key === 'holdings' ? ['symbol', 'qty', 'avg', 'ltp'] : ['symbol', 'product', 'qty', 'avg', 'ltp', 'realized', 'unrealized'];
  const head: Row = { ts: 'Time', symbol: 'Contract', side: 'Side', qty: 'Qty', type: 'Type', price: 'Price', status: 'Status', avg: 'Average', ltp: 'LTP', product: 'Product', realized: 'Realized', unrealized: 'Unrealized' }, isNum = (k: string) => ['qty', 'avg', 'ltp', 'price', 'realized', 'unrealized'].includes(k);
  return <section id={`ws${n}`} className="panel min-w-0"><header className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-2"><h2 className="text-base font-semibold">Workspace {n}{w.label ? `: ${w.label}` : ''}</h2><Light s={st.status} text={st.detail} /></header>
    <div className="p-3"><div className="mb-2 flex items-center justify-between"><h3 className="font-semibold">Broker account <Tag>Read-only</Tag></h3>{a && <span className="text-xs text-dim">{stamp(a.ts)} IST</span>}</div>
      {!a ? <Empty>{st.status === 'GREY' ? <>No broker here yet. <Link className="text-accent hover:underline" href="/brokers/">Connect one</Link></> : st.detail}</Empty> : <>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4"><Stat t="Account balance" v={inr(a.funds?.balance)} /><Stat t="Available margin" v={inr(a.funds?.margin)} /><Stat t="Realized P&L" v={pnl(a.realized)} c={tone(a.realized)} /><Stat t="Unrealized P&L" v={pnl(a.unrealized)} c={tone(a.unrealized)} /></div>
        <div className="mt-3"><Tabs value={t} onChange={setT} items={T1} /></div><div className="mt-1 max-h-64 overflow-auto">{!rows ? <p className="p-3 text-down">{a.errors[key] ?? 'Not available'}</p> : !rows.length ? <Empty>None.</Empty> : <table className="grid-table"><thead><tr>{cols.map((k) => <th key={k} className={isNum(k) ? '!text-right' : ''}>{head[k]}</th>)}</tr></thead><tbody>{rows.map((r, i) => <tr key={i}>{cols.map((k) => <td key={k} className={`${isNum(k) ? 'n' : ''} ${/realized/.test(k) ? tone(r[k]) : ''}`}>{isNum(k) ? num(r[k], k === 'qty' ? 0 : 2) : r[k] ?? DASH}</td>)}</tr>)}</tbody></table>}</div></>}</div>
    <div className="border-t p-3"><h3 className="mb-2 font-semibold">Paper trading <Tag kind="info">Paper</Tag></h3><div className="grid grid-cols-2 gap-3 sm:grid-cols-4"><Stat t="Capital in use" v={inr(live.used)} /><Stat t="Open positions" v={String(live.open)} /><Stat t="Realized P&L" v={pnl(live.realized)} c={tone(live.realized)} /><Stat t="Unrealized P&L" v={pnl(live.unrealized)} c={tone(live.unrealized)} /></div>
      <div className="mt-3"><Tabs value={p} onChange={setP} items={T2} /></div><div className="mt-1">{p === 'open' ? <Positions ws={n} /> : <div className="max-h-72 overflow-auto">{p === 'trades' ? <TradeTable rows={w.paper_positions} onOpen={setOpen} /> : <OrderTable rows={w.paper_orders} />}</div>}</div></div>
    {open && <TradeDetail id={open} onClose={() => setOpen(null)} />}</section>;
}
const CMP: [string, string, (v: number | null) => string][] = [['Available margin', 'available_margin', inr], ['Broker exposure', 'exposure', inr], ['Broker open positions', 'open_positions', (v) => num(v, 0)], ['Broker realized P&L', 'realized', pnl], ['Broker unrealized P&L', 'unrealized', pnl], ['Paper capital in use', 'paper_used', inr], ['Paper open positions', 'paper_open', (v) => num(v, 0)], ['Paper realized P&L', 'paper_realized', pnl], ['Paper unrealized P&L', 'paper_unrealized', pnl]];
export default function Workspaces() {
  const { data, error } = useApi('workspaces', ['orders'], 5000);
  return <Page title="Broker workspaces" note="Both accounts side by side. Paper trades never touch the broker accounts shown here."><Failed error={error} />
    <div className="grid items-start gap-3 lg:grid-cols-2">{data?.workspaces.map((w: Row) => <Window key={w.workspace} w={w} />)}</div>
    {data && <Panel title="Side-by-side comparison" body="overflow-x-auto"><table className="grid-table"><thead><tr><th>Measure</th><th className="!text-right">Workspace 1</th><th className="!text-right">Workspace 2</th><th className="!text-right">Total</th></tr></thead><tbody>{CMP.map(([t, k, f]) => { const [x, y] = data.comparison[k]; return <tr key={k}><td>{t}</td><td className="n">{f(x)}</td><td className="n">{f(y)}</td><td className="n font-semibold">{x == null && y == null ? DASH : x == null || y == null ? `${f(x ?? y)} (one account)` : f(x + y)}</td></tr>; })}</tbody></table></Panel>}</Page>;
}
