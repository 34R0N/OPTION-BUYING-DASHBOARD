'use client';
import { useEffect, useState } from 'react';
import { Failed, Field, Light, Page, Panel, Select, Switch, useApi } from '@/components/ui';
import { act, confirm, toast, useStore, type Row } from '@/lib/store';
import { inr, stamp } from '@/lib/fmt';

const PATHS = [['funds_path', 'Funds path', '/user/funds'], ['positions_path', 'Positions path', '/positions'], ['orders_path', 'Orders path', '/orders'], ['holdings_path', 'Holdings path', '/holdings'], ['auth_header', 'Auth header', 'Authorization'], ['auth_format', 'Auth value format', 'Bearer {access_token}'], ['key_header', 'API key header, if separate', 'X-Api-Key']];

function Connection({ w, catalog, redirect, reload }: { w: Row; catalog: Row[]; redirect: string; reload: () => void }) {
  const c = w.config, [f, setF] = useState<Row>({ broker: '', label: '', endpoint: '', secrets: {}, options: {}, share_with_llm: false }), live = useStore((s) => s.frame?.brokers[w.workspace]), src = useStore((s) => s.frame?.market.status.source_key), [busy, setBusy] = useState(false);
  const stored = JSON.stringify(c);
  useEffect(() => { if (c) setF({ broker: c.broker, label: c.label, endpoint: c.endpoint, secrets: {}, options: c.options, share_with_llm: c.share_with_llm }); }, [stored]);
  const b = catalog.find((x) => x.slug === f.broker), saved = c?.broker === f.broker ? c.saved : {}, n = w.workspace, a = w.account, st = live ?? w;
  return (
    <Panel title={`Broker workspace ${n}`} right={<Light s={st.status} text={st.detail} />}>
      <form className="space-y-3" autoComplete="off" onSubmit={async (e) => { e.preventDefault(); setBusy(true); if (await act(`brokers/${n}`, 'PUT', f, 'Connection saved')) reload(); setBusy(false); }}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Broker"><Select value={f.broker} options={[['', 'Choose a broker'], ...catalog.map((x) => [x.slug, x.name] as const)]} onChange={(v) => setF({ ...f, broker: v, endpoint: '', secrets: {} })} /></Field>
          <Field label="Display name"><input className="field" value={f.label} placeholder={b?.name} onChange={(e) => setF({ ...f, label: e.target.value })} /></Field>
        </div>
        {b && <>
          <p className="text-dim">{b.help}</p>
          <Field label="API endpoint" hint={saved && Object.keys(saved).length ? 'If you change this, type the credentials again. Saved ones are never sent to a new address.' : undefined}><input className="field" type="url" value={f.endpoint} placeholder={b.endpoint || 'https://api.yourbroker.com'} onChange={(e) => setF({ ...f, endpoint: e.target.value })} /></Field>
          <div className="grid gap-3 sm:grid-cols-2">{b.fields.map((x: Row) => <Field key={x.key} label={x.label}><input className="field" type={x.secret ? 'password' : 'text'} autoComplete="new-password" value={f.secrets[x.key] ?? ''} placeholder={saved?.[x.key] === 'saved' ? 'Saved, hidden' : saved?.[x.key] ?? (x.key === 'access_token' && b.oauth ? 'Filled in by sign-in' : '')} onChange={(e) => setF({ ...f, secrets: { ...f.secrets, [x.key]: e.target.value } })} /></Field>)}</div>
          {b.slug === 'custom' && <div className="grid gap-3 sm:grid-cols-2">{PATHS.map(([k, l, p]) => <Field key={k} label={l}><input className="field" placeholder={p} value={f.options[k] ?? ''} onChange={(e) => setF({ ...f, options: { ...f.options, [k]: e.target.value } })} /></Field>)}</div>}
          {b.oauth && <p className="rounded bg-bg p-2 text-xs"><span className="text-dim">Redirect URL for your broker app: </span><span className="break-all">{redirect}</span></p>}
          <Switch on={f.share_with_llm} onChange={(v) => setF({ ...f, share_with_llm: v })} label="Let LLMs read this account's balances, positions and open orders" />
          <div className="flex flex-wrap gap-2 border-t pt-3"><button className="btn btn-main" disabled={busy}>Save connection</button>
            {c && <><button type="button" className="btn" disabled={busy} onClick={async () => { setBusy(true); const r = await act(`brokers/${n}/test`); if (r) toast(r.message, !r.ok); reload(); setBusy(false); }}>Test connection</button>
              {b.oauth && <button type="button" className="btn" onClick={async () => { const r = await act(`brokers/${n}/oauth`); if (r) window.open(r.url, '_blank', 'noopener'); }}>Sign in with {b.name}</button>}
              {b.market && src !== `ws${n}` && <button type="button" className="btn" onClick={async () => { if (await confirm({ title: `Use ${b.name} for market data?`, body: 'Prices, the option chain and paper fills will come from this broker. Trading stays on paper.', action: 'Use this source' })) act('market/source', 'POST', { source: `ws${n}` }, 'Market data source changed'); }}>Use for market data</button>}
              <button type="button" className="btn ml-auto text-down" onClick={async () => { if (await confirm({ title: `Delete the workspace ${n} connection?`, body: 'The saved credentials are deleted. Your paper trades stay.', action: 'Delete', danger: true }) && await act(`brokers/${n}`, 'DELETE', undefined, 'Connection deleted')) { setF({ broker: '', label: '', endpoint: '', secrets: {}, options: {}, share_with_llm: false }); reload(); } }}>Delete</button></>}</div>
        </>}
      </form>
      {a && <dl className="mt-3 grid grid-cols-3 gap-3 border-t pt-3 sm:grid-cols-6">{[['Balance', inr(a.funds?.balance)], ['Margin', inr(a.funds?.margin)], ['Positions', a.positions?.length ?? 'Failed'], ['Orders', a.orders?.length ?? 'Failed'], ['Holdings', a.holdings?.length ?? 'Failed'], ['Checked', stamp(w.checked)]].map(([k, v]) => <div key={k}><dt className="text-xs text-dim">{k}</dt><dd className="font-semibold">{v}</dd></div>)}</dl>}
    </Panel>
  );
}
export default function Brokers() {
  const { data, error, load } = useApi('brokers', ['broker']);
  return <Page title="API connections" note="Credentials are encrypted on the server and never sent back to this page. Connections are read-only: connecting a broker does not turn on live trading."><Failed error={error} />
    <div className="flex flex-wrap gap-4 text-dim"><Light s="GREEN" text="Connected and signed in" /><Light s="YELLOW" text="Connecting or partly connected" /><Light s="RED" text="Disconnected or sign-in failed" /><Light s="GREY" text="Not configured" /></div>
    <div className="grid items-start gap-3 xl:grid-cols-2">{data?.workspaces.map((w: Row) => <Connection key={w.workspace} w={w} catalog={data.catalog} redirect={data.redirect_url} reload={load} />)}</div></Page>;
}
