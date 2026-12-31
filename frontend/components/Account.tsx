'use client';
import { useStore } from '@/lib/store';
import { DASH, inr, num, pnl, tone } from '@/lib/fmt';
import { useApi } from './ui';

export default function AccountStrip() {
  const a = useStore((s) => s.frame?.account), kind = a?.kind, { data: p } = useApi('performance', ['orders'], 30000);
  const same = p?.kind === kind ? p : null;
  const items: [string, string, string?, string?][] = [['Paper balance', inr(a?.balance)], ['Available capital', inr(a?.available)], ['Day P&L', pnl(a?.day_pnl), tone(a?.day_pnl)], ['Overall P&L', pnl(a?.total_pnl), tone(a?.total_pnl)],
    ['Win rate', same?.win_rate == null ? DASH : `${num(same.win_rate, 1)}%`], ['Profit factor', num(same?.profit_factor)], ['Max drawdown', same?.max_drawdown == null ? DASH : `${inr(same.max_drawdown)} (${num(same.max_drawdown_pct, 1)}%)`],
    ['Sharpe ratio', same?.sharpe != null ? num(same.sharpe) : DASH, '', same && same.sharpe == null ? `Needs ${same.sharpe_min_days} trading days, has ${same.sharpe_days}` : '']];
  return <div className="panel px-3 py-2"><div className="grid grid-cols-[repeat(auto-fit,minmax(112px,1fr))] gap-x-4 gap-y-2">{items.map(([t, v, c, n]) => <div key={t} title={n}><div className="text-xs text-dim">{t}</div><div className={`text-[16px] font-semibold ${c ?? ''}`}>{v}</div>{n && <div className="text-xs text-dim">{n}</div>}</div>)}</div>
    {kind === 'SIM' && <p className="mt-1.5 text-xs text-warn">These results come from simulated prices. They are kept apart from results on market data.</p>}</div>;
}
