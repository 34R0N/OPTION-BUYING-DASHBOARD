'use client';
import { CandlestickSeries, ColorType, HistogramSeries, LineSeries, LineStyle, createChart, createSeriesMarkers, type IChartApi, type IPriceLine, type ISeriesApi, type ISeriesMarkersPluginApi, type Time } from 'lightweight-charts';
import { useEffect, useRef, useState } from 'react';
import { useStore, type Row } from '@/lib/store';
import { num } from '@/lib/fmt';
import { DataTag } from './Shell';
import { Empty, Panel, Switch, Tabs, useApi } from './ui';

const IST = 19800, at = (t: number) => (t + IST) as Time;
const LINES = [['ema9', 'EMA 9', '#338ced'], ['ema21', 'EMA 21', '#e76624'], ['vwap', 'VWAP', '#00a888']] as const;

export default function Chart({ height = 340 }: { height?: number }) {
  const box = useRef<HTMLDivElement>(null), chart = useRef<IChartApi | null>(null), s = useRef<Record<string, ISeriesApi<any>>>({}), marks = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const levels = useRef<IPriceLine[]>([]), last = useRef<{ time: Time; open: number; high: number; low: number; close: number } | null>(null), fitted = useRef('');
  const [tf, setTf] = useState<'1' | '3' | '5' | '15'>('5'), [smc, setSmc] = useState(true), [hover, setHover] = useState<Row | null>(null);
  const { data, error } = useApi(`candles?tf=${tf}`, [], 4000), { data: an } = useApi(smc ? `analysis?tf=${tf}` : null, [], 8000);
  const spot = useStore((x) => x.frame?.market.spot?.ltp);

  useEffect(() => {
    const c = (chart.current = createChart(box.current!, { autoSize: true, layout: { background: { type: ColorType.Solid, color: '#12161a' }, textColor: '#9aa5af', fontFamily: "'Inter Variable', system-ui", fontSize: 11 },
      grid: { vertLines: { color: '#1a2026' }, horzLines: { color: '#1a2026' } }, timeScale: { timeVisible: true, borderColor: '#262e36' }, rightPriceScale: { borderColor: '#262e36' }, crosshair: { mode: 0 } }));
    s.current.candle = c.addSeries(CandlestickSeries, { upColor: '#2fbf85', downColor: '#f0686a', borderVisible: false, wickUpColor: '#2fbf85', wickDownColor: '#f0686a' });
    s.current.vol = c.addSeries(HistogramSeries, { priceScaleId: 'vol', priceFormat: { type: 'volume' }, color: '#35404a', lastValueVisible: false, priceLineVisible: false });
    c.priceScale('vol').applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    for (const [k, , color] of LINES) s.current[k] = c.addSeries(LineSeries, { color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
    marks.current = createSeriesMarkers(s.current.candle, []);
    c.subscribeCrosshairMove((p) => { const d = p.time ? (p.seriesData.get(s.current.candle) as Row) : null; setHover(d ? { ...d, ...Object.fromEntries(LINES.map(([k]) => [k, (p.seriesData.get(s.current[k]) as Row)?.value])) } : null); });
    return () => { c.remove(); levels.current = []; };
  }, []);

  useEffect(() => {
    if (!data || String(data.tf) !== tf) return;
    const cs: number[][] = data.candles;
    s.current.candle.setData(cs.map((c) => ({ time: at(c[0]), open: c[1], high: c[2], low: c[3], close: c[4] })));
    s.current.vol.setData(cs.map((c) => ({ time: at(c[0]), value: c[5] || 0 })));
    for (const [k] of LINES) s.current[k].setData(data[k].map((p: number[]) => ({ time: at(p[0]), value: p[1] })));
    const l = cs.at(-1);
    last.current = l ? { time: at(l[0]), open: l[1], high: l[2], low: l[3], close: l[4] } : null;
    const key = tf + data.kind;
    if (cs.length && fitted.current !== key) { chart.current!.timeScale().setVisibleLogicalRange({ from: Math.max(0, cs.length - 90), to: cs.length + 4 }); fitted.current = key; }
  }, [data, tf]);

  useEffect(() => { const l = last.current; if (l && spot) { l.close = spot; l.high = Math.max(l.high, spot); l.low = Math.min(l.low, spot); s.current.candle.update(l); } }, [spot]);

  useEffect(() => {
    levels.current.forEach((l) => s.current.candle.removePriceLine(l)); levels.current = [];
    if (!smc || !an || String(an.timeframe) !== tf) return void marks.current?.setMarkers([]);
    const ev = [...an.events.map((e: Row) => ({ ...e, text: e.type })), ...an.sweeps.map((e: Row) => ({ ...e, text: 'Sweep' }))].sort((a, b) => a.t - b.t);
    marks.current?.setMarkers(ev.map((e) => ({ time: at(e.t), position: e.dir === 'bull' ? 'belowBar' : 'aboveBar', shape: e.dir === 'bull' ? 'arrowUp' : 'arrowDown', color: e.dir === 'bull' ? '#2fbf85' : '#f0686a', text: e.text })));
    for (const [side, name] of [['support', 'Support'], ['resistance', 'Resistance']] as const) for (const l of an.levels[side].slice(0, 2))
      levels.current.push(s.current.candle.createPriceLine({ price: l.level, color: '#6b7680', lineWidth: 1, lineStyle: LineStyle.Dashed, title: name, axisLabelVisible: false }));
  }, [an, smc, tf]);

  return (
    <Panel title={<span className="flex items-center gap-2">NIFTY 50 <DataTag /></span>} body="relative" right={<><Switch on={smc} onChange={setSmc} label="Structure" /><Tabs value={tf} onChange={setTf} items={[['1', '1m'], ['3', '3m'], ['5', '5m'], ['15', '15m']]} /></>}>
      <div className="flex min-h-7 flex-wrap items-center gap-x-4 px-3 pt-1 text-xs text-dim">
        {LINES.map(([k, t, c]) => <span key={k} className="inline-flex items-center gap-1.5"><span className="h-0.5 w-3.5" style={{ background: c }} />{t}{hover?.[k] != null ? ` ${num(hover[k])}` : data && !data[k].length ? ' (no data)' : ''}</span>)}
        {hover && <span className="text-ink">O {num(hover.open)} H {num(hover.high)} L {num(hover.low)} C {num(hover.close)}</span>}
      </div>
      <div ref={box} style={{ height }} />
      {(error || (data && !data.candles.length)) && <div className="absolute inset-0 grid place-items-center"><Empty>{error ? `Candles did not load: ${error}` : 'No candles from the data source yet.'}</Empty></div>}
    </Panel>
  );
}
