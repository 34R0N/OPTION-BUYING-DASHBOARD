'use client';
import { useState } from 'react';
import { ButtonEditor, FireButton, HookTable, Positions, Ticket, expiries, hookLight, ruleText, strikeName } from '@/components/Trade';
import { Greeks } from '@/components/Market';
import { Failed, Light, Page, Panel, Switch, Tabs, useApi } from '@/components/ui';
import { act, toast, type Row } from '@/lib/store';
import { stamp } from '@/lib/fmt';

function Card({ b, onEdit }: { b: Row; onEdit: () => void }) {
  const p = b.params, [c, t] = hookLight(b.hook_status), exit = b.slot === 'EXIT_ALL';
  const save = (x: Row) => act(`buttons/${b.slot}`, 'PUT', { name: b.name, enabled: b.enabled, deliver: b.deliver, inbound: b.inbound, params: exit ? null : p, ...x });
  const rows: [string, string][] = exit ? [['Closes', 'Every paper position'], ['Also', 'Cancels waiting orders']] : [['Order', p.order_type === 'LIMIT' ? `Limit, ${p.limit_offset} below ask` : 'Market'], ['Strike', strikeName(p.strike_offset)], ['Expiry', expiries[p.expiry_index][1]], ['Stop / target', `${ruleText(p.sl)} / ${ruleText(p.target)}`], ['Trailing stop', ruleText(p.trail)]];
  return <div className="panel flex flex-col gap-3 p-3"><FireButton b={b} big />
    <div className="flex items-center justify-between"><Switch on={b.enabled} onChange={(v) => save({ enabled: v })} label={b.enabled ? 'On' : 'Off'} /><button className="btn" onClick={onEdit}>Settings</button></div>
    <dl className="space-y-1">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-2"><dt className="text-dim">{k}</dt><dd className="text-right">{v}</dd></div>)}</dl>
    <div className="mt-auto space-y-1 border-t pt-2"><div className="flex items-center justify-between gap-2"><Light s={c} text={t} /><button className="btn" disabled={!b.has_url} onClick={async () => { const r = await act(`buttons/${b.slot}/test`); if (r) toast(r.message, !r.ok); }}>Test</button></div>
      {b.has_url && <p className="text-xs break-all text-dim">{b.url_hint} {b.deliver ? '(sending)' : '(not sending)'}</p>}
      <p className="text-xs text-dim">Last run {b.last_at ? stamp(b.last_at) : 'never'}</p>{b.last_response && <p className="text-xs">{b.last_response}</p>}</div></div>;
}
export default function Execution() {
  const { data, error } = useApi<Row[]>('buttons', ['buttons']), [edit, setEdit] = useState<string | null>(null), [slot, setSlot] = useState('ALL');
  const { data: log } = useApi<Row[]>(`logs/webhooks?limit=100${slot === 'ALL' ? '' : `&slot=${slot}`}`, ['webhooks']), b = data?.find((x) => x.slot === edit);
  return <Page title="Execution panel" note="Every press goes through the risk engine and the paper trading engine. Nothing here can reach a real order endpoint."><Failed error={error} />
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{data?.map((x) => <div key={x.slot} className={`grid ${x.slot === 'EXIT_ALL' ? 'sm:col-span-2 lg:col-span-3' : ''}`}><Card b={x} onEdit={() => setEdit(x.slot)} /></div>)}</div>
    <div className="grid gap-3 xl:grid-cols-[320px_minmax(0,1fr)]"><div className="space-y-3"><Ticket /><Greeks /></div><Positions /></div>
    <Panel title="Execution history" right={<Tabs value={slot} onChange={setSlot} items={[['ALL', 'All'], ...(data ?? []).map((x) => [x.slot, x.name] as const)]} />} body="max-h-96 overflow-auto"><HookTable rows={log ?? []} /></Panel>
    {b && <ButtonEditor b={b} onClose={() => setEdit(null)} />}</Page>;
}
