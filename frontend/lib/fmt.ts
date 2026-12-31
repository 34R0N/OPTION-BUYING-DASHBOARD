export const DASH = '–';
const f = (d: number) => new Intl.NumberFormat('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
const f0 = f(0), f2 = f(2);
export const num = (v: number | null | undefined, d = 2) => (v == null ? DASH : (d === 2 ? f2 : d === 0 ? f0 : f(d)).format(v));
export const inr = (v: number | null | undefined, d = 0) => (v == null ? DASH : (v < 0 ? '−' : '') + '₹' + num(Math.abs(v), d));
export const pnl = (v: number | null | undefined, d = 0) => (v == null ? DASH : (v > 0 ? '+' : v < 0 ? '−' : '') + '₹' + num(Math.abs(v), d));
export const signed = (v: number | null | undefined, d = 2) => (v == null ? DASH : (v > 0 ? '+' : v < 0 ? '−' : '') + num(Math.abs(v), d));
export const tone = (v: number | null | undefined) => (!v ? '' : v > 0 ? 'text-up' : 'text-down');
export const compact = (v: number | null | undefined) => {
  if (v == null) return DASH;
  const a = Math.abs(v), s = v < 0 ? '−' : '';
  return s + (a >= 1e7 ? (a / 1e7).toFixed(2) + ' Cr' : a >= 1e5 ? (a / 1e5).toFixed(1) + ' L' : a >= 1e3 ? (a / 1e3).toFixed(1) + 'K' : a.toFixed(0));
};
const opt = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', hour12: false, ...o });
const T = opt({ hour: '2-digit', minute: '2-digit', second: '2-digit' }), D = opt({ day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit' }), E = opt({ day: '2-digit', month: 'short', year: 'numeric' });
export const time = (s?: string | null) => (s ? T.format(new Date(s)) : DASH);
export const stamp = (s?: string | null) => (s ? D.format(new Date(s)) : DASH);
export const day = (s?: string | null) => (s ? E.format(new Date(s.length === 10 ? s + 'T12:00:00+05:30' : s)) : DASH);
