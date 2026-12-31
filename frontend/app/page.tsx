'use client';
import AccountStrip from '@/components/Account';
import Chart from '@/components/Chart';
import { AnalysisPanel, ChainPanel, ConsensusPanel, Depth, Greeks, MarketStats } from '@/components/Market';
import { ButtonsPanel, Logs, Positions, SignalList } from '@/components/Trade';

export default function Dashboard() {
  return (
    <div className="grid gap-2 p-2 xl:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0 space-y-2">
        <AccountStrip /><MarketStats /><Chart />
        <div className="grid gap-2 2xl:grid-cols-2"><ChainPanel height="376px" /><div className="space-y-2"><ConsensusPanel /><AnalysisPanel /></div></div>
      </div>
      <aside className="min-w-0 space-y-2"><ButtonsPanel /><Positions /><Greeks /><SignalList /><Depth /></aside>
      <div className="min-w-0 xl:col-span-2"><Logs /></div>
    </div>
  );
}
