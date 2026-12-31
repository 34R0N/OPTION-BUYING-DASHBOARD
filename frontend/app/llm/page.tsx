'use client';
import { useState } from 'react';
import { Plan, biasTag } from '@/components/Market';
import { Empty, Failed, Field, Light, Num, Page, Panel, Select, Switch, Tabs, Tag, useApi } from '@/components/ui';
import { act, confirm, toast, type Row } from '@/lib/store';
import { DASH, num, stamp, time } from '@/lib/fmt';

const light = (s: string) => ({ CONNECTED: 'GREEN', FAILED: 'RED' }[s] ?? 'GREY');
type Mode = 'single' | 'multi' | 'consensus';
const MODES = [['single', 'Single'], ['multi', 'Multi-LLM'], ['consensus', 'Consensus']] as const;
const ABOUT: Record<Mode, string> = { single: 'One model analyses the market on its own.', multi: 'Every enabled model analyses the same data separately.', consensus: 'Every enabled model answers, then the default model weighs the answers and writes one view.' };

function Provider({ p, models, reload }: { p: Row; models: Row[]; reload: () => void }) {
  const [list, setList] = useState<string[] | null>(null), [name, setName] = useState(''), [busy, setBusy] = useState('');
  const fetchList = async () => { setBusy('list'); const r = await act(`llm/providers/${p.id}/models`, 'GET', undefined); setBusy(''); if (r) { setList(r.models); if (r.provider.status === 'FAILED') toast(r.provider.status_detail, true); reload(); } };
  return <div className="border-b p-3 last:border-0"><div className="flex flex-wrap items-center gap-3"><span className="font-semibold">{p.name}</span><Light s={light(p.status)} text={p.status_detail || 'Not tested'} /><span className="ml-auto flex gap-2"><button className="btn" disabled={!!busy} onClick={fetchList}>{busy === 'list' ? 'Testing' : 'Test and list models'}</button><button className="btn text-down" onClick={async () => { if (await confirm({ title: `Delete ${p.name}?`, body: 'Its API key and models are deleted. Past analyses stay.', action: 'Delete', danger: true }) && await act(`llm/providers/${p.id}`, 'DELETE', undefined, 'Provider deleted')) reload(); }}>Delete</button></span></div>
    {models.map((m) => <div key={m.id} className="mt-2 flex flex-wrap items-center gap-3 rounded bg-bg px-3 py-2"><Switch hide on={m.enabled} label={`${m.model} on`} onChange={async (v) => { await act(`llm/models/${m.id}`, 'PATCH', { enabled: v }); reload(); }} /><span className="font-medium break-all">{m.model}</span>{m.is_default ? <Tag kind="info">Default</Tag> : <button className="text-accent hover:underline" onClick={async () => { await act(`llm/models/${m.id}`, 'PATCH', { is_default: true }); reload(); }}>Make default</button>}
      <span className="text-dim"><Light s={light(m.status)} text={m.status_detail || 'Not tested'} /></span><span className="ml-auto flex gap-2"><button className="btn" disabled={busy === 'm' + m.id} onClick={async () => { setBusy('m' + m.id); await act(`llm/models/${m.id}/test`); setBusy(''); reload(); }}>{busy === 'm' + m.id ? 'Testing' : 'Test'}</button><button className="btn" onClick={async () => { await act(`llm/models/${m.id}`, 'DELETE', undefined); reload(); }}>Remove</button></span></div>)}
    <form className="mt-2 flex gap-2" onSubmit={async (e) => { e.preventDefault(); if (name && await act('llm/models', 'POST', { provider_id: p.id, model: name })) { setName(''); reload(); } }}><input className="field max-w-sm" aria-label="Model ID" list={`m${p.id}`} placeholder={list ? 'Choose or type a model ID' : 'Model ID (test first to see the list)'} value={name} onChange={(e) => setName(e.target.value)} /><datalist id={`m${p.id}`}>{list?.map((x) => <option key={x} value={x} />)}</datalist><button className="btn" disabled={!name}>Add model</button></form></div>;
}
function Add({ catalog, reload }: { catalog: Row[]; reload: () => void }) {
  const [f, setF] = useState({ kind: 'anthropic', name: '', base_url: '', api_key: '' }), url = catalog.find((c) => c.kind === f.kind)?.needs_url;
  return <Panel title="Add a provider"><form className="space-y-3" autoComplete="off" onSubmit={async (e) => { e.preventDefault(); if (await act('llm/providers', 'POST', f, 'Provider added. Test it to see its models')) { setF({ ...f, name: '', base_url: '', api_key: '' }); reload(); } }}>
    <Field label="Provider"><Select value={f.kind} options={catalog.map((c) => [c.kind, c.name] as const)} onChange={(v) => setF({ ...f, kind: v })} /></Field>
    {url && <><Field label="Name"><input className="field" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field><Field label="Base URL"><input className="field" required placeholder="https://api.example.com/v1" value={f.base_url} onChange={(e) => setF({ ...f, base_url: e.target.value })} /></Field></>}
    <Field label="API key" hint="Encrypted on the server. It is never shown again."><input className="field" type="password" required autoComplete="new-password" value={f.api_key} onChange={(e) => setF({ ...f, api_key: e.target.value })} /></Field><button className="btn btn-main">Add provider</button></form></Panel>;
}
function View({ a, title, sub, warnings, main }: { a: Row; title: string; sub?: string; warnings: string[]; main?: boolean }) {
  return <article className={`rounded border p-3 ${main ? 'border-accent/60' : ''}`}><header className="mb-2 flex flex-wrap items-center gap-2"><h3 className="font-semibold break-all">{title}</h3>{biasTag(a.bias)}<span>{num(a.confidence, 0)}% confidence</span><span className="ml-auto text-xs text-dim">{sub}</span></header><Plan a={a} />{warnings.map((w) => <p key={w} className="mt-2 text-warn">Check: {w}</p>)}
    <p className="mt-2 max-w-[75ch] whitespace-pre-line">{a.reasoning}</p>{a.portfolio && <p className="mt-2 max-w-[75ch] whitespace-pre-line text-dim"><b className="font-medium text-ink">Accounts: </b>{a.portfolio}</p>}<p className="mt-2 text-xs break-words text-dim">Data used: {a.data_used.join(', ') || 'none named'}</p></article>;
}
function Detail({ id }: { id: number }) {
  const { data: a } = useApi(`llm/analyses/${id}`, ['llm']);
  if (!a) return <Empty>Loading</Empty>;
  const good = a.results.filter((r: Row) => r.analysis), s = a.snapshot;
  return <div className="space-y-3"><p className="text-dim">Run {stamp(a.ts)} IST on <Tag kind={s.data_label === 'LIVE' ? 'up' : 'warn'}>{s.data_label}</Tag> data from {s.data_source}, price time {time(s.price_timestamp)}.</p>
    {(a.status === 'QUEUED' || a.status === 'RUNNING') && <Empty>Models are working. This can take a minute or two.</Empty>}{a.error && <p className="text-down">{a.error}</p>}
    {a.consensus && <View main a={a.consensus} title={`Consensus by ${a.consensus.model}`} sub={`${a.consensus.votes.bullish} bullish, ${a.consensus.votes.bearish} bearish, ${a.consensus.votes.neutral} neutral`} warnings={a.consensus.warnings} />}
    {good.length > 1 && <div className="overflow-x-auto"><table className="grid-table"><thead><tr><th>Model</th><th>Bias</th><th>Trade</th>{['Entry', 'Stop', 'Target', 'R:R', 'Confidence'].map((h) => <th key={h} className="!text-right">{h}</th>)}</tr></thead><tbody>{good.map((r: Row) => <tr key={r.model_id}><td>{r.model}</td><td>{biasTag(r.analysis.bias)}</td><td>{r.analysis.action === 'NO_TRADE' ? 'None' : `${num(r.analysis.strike, 0)} ${r.analysis.action.slice(4)}`}</td>{['entry', 'stop_loss', 'target', 'risk_reward', 'confidence'].map((k) => <td key={k} className="n">{num(r.analysis[k], k === 'confidence' ? 0 : 2)}</td>)}</tr>)}</tbody></table></div>}
    {a.results.map((r: Row) => r.analysis ? <View key={r.model_id} a={r.analysis} title={r.model} sub={`${r.provider} · ${time(r.ts)} · ${r.seconds} s`} warnings={r.warnings} /> : <p key={r.model_id} className="rounded border border-down/50 p-3"><b>{r.model}</b> <span className="text-down">{r.error}</span></p>)}
    <details className="rounded border p-3"><summary className="cursor-pointer font-medium">Exact data sent to the models</summary>{s.unavailable.length > 0 && <p className="mt-2 text-dim">Marked unavailable: {s.unavailable.join(', ')}</p>}<pre className="mt-2 max-h-96 overflow-auto text-xs">{JSON.stringify(s, null, 1)}</pre></details></div>;
}
export default function LLM() {
  const { data, error, load } = useApi('llm'), { data: runs } = useApi<Row[]>('llm/analyses?limit=30', ['llm']);
  const [mode, setMode] = useState<Mode>('consensus'), [one, setOne] = useState(0), [sel, setSel] = useState<number | null>(null), ms: Row[] = data?.models ?? [], on = ms.filter((m) => m.enabled), cur = sel ?? runs?.[0]?.id;
  return <Page title="LLM management" note="Models receive read-only market data, plus broker figures only where you allow it. They never see credentials and cannot place orders."><Failed error={error} />
    <div className="grid items-start gap-3 xl:grid-cols-[minmax(0,1fr)_320px]"><div className="space-y-3">
      <Panel title="Providers and models" body="">{!data?.providers.length ? <Empty>No providers yet. Add one with its API key.</Empty> : data.providers.map((p: Row) => <Provider key={p.id} p={p} models={ms.filter((m) => m.provider_id === p.id)} reload={load} />)}</Panel>
      <Panel title="Analysis" right={runs && runs.length > 0 && <Select label="Past analyses" className="!w-auto" value={cur ?? 0} options={runs.map((r) => [r.id, `${stamp(r.ts)}, ${r.mode}, ${r.status.toLowerCase()}`] as const)} onChange={setSel} />}>{cur ? <Detail key={cur} id={cur} /> : <Empty>No analysis has run yet.</Empty>}</Panel></div>
      <div className="space-y-3"><Panel title="Run an analysis"><div className="space-y-3"><Tabs value={mode} onChange={setMode} items={MODES} /><p className="text-dim">{ABOUT[mode]}</p>
        {mode === 'single' && on.length > 0 && <Field label="Model"><Select value={one || (on.find((m) => m.is_default) ?? on[0]).id} options={on.map((m) => [m.id, m.model] as const)} onChange={setOne} /></Field>}
        <button className="btn btn-main w-full py-2" disabled={!on.length} onClick={async () => { const r = await act('llm/analyse', 'POST', { mode, model_id: mode === 'single' && one ? one : null }); if (r) setSel(r.id); }}>Analyse the market now</button><p className="text-xs text-dim">{on.length} model{on.length === 1 ? '' : 's'} on. Each run is billed by your providers.</p></div></Panel>
        {data && <Auto key={JSON.stringify(data.settings)} s={data.settings} reload={load} />}{data && <Add catalog={data.catalog} reload={load} />}</div></div></Page>;
}
function Auto({ s, reload }: { s: Row; reload: () => void }) {
  const [f, setF] = useState(s);
  return <Panel title="Scheduled analysis"><div className="space-y-3"><Field label="Run every, minutes" hint="0 turns it off. It runs only while the market is open."><Num value={f.auto_minutes} min={0} max={240} onChange={(v) => setF({ ...f, auto_minutes: Math.round(v) })} /></Field><Field label="Mode"><Select value={f.auto_mode} options={MODES} onChange={(v) => setF({ ...f, auto_mode: v })} /></Field><button className="btn" onClick={async () => { await act('llm/settings', 'PUT', f, 'Schedule saved'); reload(); }}>Save schedule</button></div></Panel>;
}
