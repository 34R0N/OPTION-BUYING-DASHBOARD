'use client';
import { ChainTable, Depth, ExpiryPick, Greeks, MarketStats } from '@/components/Market';
import { DataTag } from '@/components/Shell';
import { Ticket } from '@/components/Trade';
import { Page, Panel, useApi } from '@/components/ui';
import { time } from '@/lib/fmt';
import { useStore } from '@/lib/store';

export default function OptionChain() {
  const e = useStore((s) => s.frame?.market.expiry), { data } = useApi(`chain?e=${e ?? ''}`, [], 2000), chain = data?.chain;
  return <Page title="Option chain" note="Select a call or put premium to see its Greeks and trade it on paper."><MarketStats />
    <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_320px]"><Panel title={<span className="flex items-center gap-2">NIFTY <DataTag /></span>} right={<><span className="text-xs">Calls left, puts right · {time(chain?.ts)} IST</span><ExpiryPick /></>} body=""><ChainTable full rows={chain?.rows ?? []} max="calc(100vh - 290px)" /></Panel>
      <div className="space-y-3"><Greeks /><Ticket /><Depth /></div></div></Page>;
}
