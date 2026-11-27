import { useCallback, useEffect, useMemo, useState } from "react";
import { Notice } from "@/components/feeding/Notice";
import { Figure, FigureRow } from "@/components/Figure";
import { RefreshButton } from "@/components/RefreshButton";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Axes, HEIGHT, PAD, Periods, Pill, shortDay, useWidth, YieldChart } from "@/components/milking/MilkCharts";
import { isError } from "@/lib/frappe";
import {
  fetchMilkDashboard,
  niceRange,
  type MilkDashboard,
  type PeriodComparison,
  type SessionRow,
} from "@/lib/milk-charts";
import { fmt } from "@/lib/utils";

/**
 * The Milking dashboard's comparisons: herds against each other, this period
 * against the one before, morning against afternoon and evening, and the milk
 * that is not for sale (colostrum, antibiotic) kept apart from the saleable
 * figure. One server call feeds all of it. Same hand-drawn SVG and theme tokens
 * as the charts beside it (MilkCharts), so light and dark both read.
 */

const CURRENT = "var(--sd-data-indigo)";
const PREVIOUS = "var(--sd-data-amber)";

/** This period's daily total against the previous period's, day for day. */
export function PeriodChart({ c, days }: { c: PeriodComparison; days: string[] }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const plotW = width - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const hi = useMemo(() => niceRange(0, Math.max(1, ...c.current_kg, ...c.previous_kg))[1], [c]);
  const step = useMemo(() => niceRange(0, Math.max(1, ...c.current_kg, ...c.previous_kg))[2], [c]);
  const x = (i: number) => PAD.left + (days.length <= 1 ? plotW / 2 : (i / (days.length - 1)) * plotW);
  const y = (v: number) => PAD.top + plotH - (v / (hi || 1)) * plotH;
  const path = (vals: number[]) => vals.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const ticks: number[] = [];
  for (let v = 0; v <= hi + step / 2; v += step) ticks.push(Number(v.toFixed(6)));

  function onMove(e: React.MouseEvent<SVGRectElement>) {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / (box.width || 1)) * plotW;
    setHover(Math.min(days.length - 1, Math.max(0, Math.round((px / (plotW || 1)) * (days.length - 1)))));
  }
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-[var(--sd-text)]" aria-label="Periods">
        <li className="flex items-center gap-2"><span aria-hidden className="h-[2px] w-4 rounded-full" style={{ background: CURRENT }} />This period</li>
        <li className="flex items-center gap-2"><span aria-hidden className="h-0 w-4 border-t-2 border-dashed" style={{ borderColor: PREVIOUS }} />Previous period</li>
      </ul>
      <div ref={ref} className="relative w-full">
        <svg width={width} height={HEIGHT} role="img" aria-label="Saleable milk per day, this period against the previous period" className="block">
          <Axes width={width} ticks={ticks} y={y} days={days} plotW={plotW} plotH={plotH} fmt={(t) => String(Math.round(t))} />
          {hover != null && <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + plotH} stroke="var(--sd-muted)" strokeDasharray="3 3" />}
          <path d={path(c.previous_kg)} fill="none" stroke={PREVIOUS} strokeWidth={2} strokeDasharray="5 4" strokeLinejoin="round" />
          <path d={path(c.current_kg)} fill="none" stroke={CURRENT} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          {hover != null && (
            <>
              <circle cx={x(hover)} cy={y(c.current_kg[hover])} r={4.5} fill={CURRENT} stroke="var(--sd-card)" strokeWidth={2} />
              <circle cx={x(hover)} cy={y(c.previous_kg[hover])} r={4.5} fill={PREVIOUS} stroke="var(--sd-card)" strokeWidth={2} />
            </>
          )}
          <rect x={PAD.left} y={PAD.top} width={Math.max(plotW, 1)} height={plotH} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHover(null)} />
        </svg>
        {hover != null && (
          <div role="tooltip" className="pointer-events-none absolute top-2 z-10 min-w-[11rem] rounded-md border border-[var(--sd-line)] bg-[var(--sd-card)] px-3 py-2 text-[12px] shadow-[var(--sd-shadow-2)]"
            style={{ left: Math.min(Math.max(x(hover) + 12, 0), width - 210) }}>
            <div className="flex justify-between gap-4"><span>{shortDay(days[hover])}</span><span className="tabular-nums">{c.current_kg[hover]} kg</span></div>
            <div className="flex justify-between gap-4 text-[var(--sd-muted)]"><span>{shortDay(c.previous_days[hover])}</span><span className="tabular-nums">{c.previous_kg[hover]} kg</span></div>
          </div>
        )}
      </div>
    </div>
  );
}

/** Morning, afternoon and evening: average saleable kg a day, with yield per cow to say when cows give most. */
export function SessionBars({ sessions, best }: { sessions: SessionRow[]; best: string | null }) {
  const max = Math.max(1, ...sessions.map((s) => s.avg_kg));
  return (
    <div className="grid gap-4 sm:grid-cols-3" data-testid="session-bars">
      {sessions.map((s) => {
        const top = s.key === best;
        return (
          <div key={s.key} className={"flex flex-col gap-2 rounded-lg border p-3 " + (top ? "border-[var(--sd-ink)]" : "border-[var(--sd-line)]")}>
            <div className="flex items-baseline justify-between">
              <span className="text-[13px] font-medium text-[var(--sd-ink)]">{s.label}</span>
              <span className="text-[11px] text-[var(--sd-quiet)]">{s.hours}</span>
            </div>
            <div className="h-24 w-full rounded bg-[var(--sd-bg-soft)]" role="img" aria-label={`${s.label}: ${s.avg_kg} kg a day on average`}>
              <div className="flex h-full items-end">
                <div className="w-full rounded-b" style={{ height: `${(s.avg_kg / max) * 100}%`, background: top ? CURRENT : "var(--sd-data-cyan)" }} />
              </div>
            </div>
            <div className="text-[12px] text-[var(--sd-text)]">
              <div><b className="tabular-nums">{fmt(s.avg_kg)}</b> kg a day, {s.share_pct}% of the milk</div>
              <div className="text-[var(--sd-muted)]">
                {s.per_cow_kg == null ? "no cow count" : `${s.per_cow_kg} kg per cow`}
                {top ? " · most per cow" : ""}
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function MilkComparisonCards() {
  const [days, setDays] = useState(30);
  const [perCow, setPerCow] = useState(false);
  const [data, setData] = useState<MilkDashboard | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    const r = await fetchMilkDashboard(days);
    if (isError(r)) setError(r.error);
    else { setError(""); setData(r); }
    setBusy(false);
  }, [days]);
  useEffect(() => { void load(); }, [load]);

  const p = data?.purposes;
  const cmp = data?.comparison;
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Saleable, colostrum and antibiotic milk</CardTitle>
          <CardDescription>
            Colostrum is kept for the calves and antibiotic milk is withheld; neither is counted in the saleable figure.
          </CardDescription>
          <div className="flex flex-wrap items-center gap-3 pt-2">
            <Periods value={days} onChange={setDays} />
            <RefreshButton onClick={load} loading={busy} label="the comparisons" />
          </div>
        </CardHeader>
        <CardContent>
          {error ? <Notice tone="error">{error}</Notice> : (
            <FigureRow>
              <Figure loading={!p} label="Saleable" value={fmt(p?.normal_kg ?? 0)} unit="kg" />
              <Figure loading={!p} label="Colostrum" value={fmt(p?.colostrum_kg ?? 0)} unit="kg" hint="into the colostrum store" />
              <Figure loading={!p} label="Antibiotic milk" value={fmt(p?.antibiotic_kg ?? 0)} unit="kg" hint="withheld, not sold" />
              <Figure loading={!p} label="Other discards" value={fmt(p?.other_discard_kg ?? 0)} unit="kg" />
            </FigureRow>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Herds against each other</CardTitle>
          <CardDescription>One line per herd, saleable kilograms a day.</CardDescription>
          <div className="flex gap-3 pt-2"><Pill on={perCow} onClick={() => setPerCow((v) => !v)}>Per cow</Pill></div>
        </CardHeader>
        <CardContent>
          {!data ? <p className="text-[13px] text-[var(--sd-muted)]">Looking…</p>
            : !data.herds || data.herds.length === 0 ? <p className="text-[13px] text-[var(--sd-muted)]">No milkings in the last {days} days.</p>
            : <YieldChart data={data} perCow={perCow} />}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>This period against the last</CardTitle>
          <CardDescription>
            {cmp && cmp.current_total != null
              ? `${fmt(cmp.current_total)} kg against ${fmt(cmp.previous_total)} kg in the ${days} days before`
                + (cmp.change_pct == null ? "." : `, ${cmp.change_pct >= 0 ? "up" : "down"} ${Math.abs(cmp.change_pct)}%.`)
              : "Looking…"}
          </CardDescription>
        </CardHeader>
        <CardContent>
          {!data ? null
            : cmp && Array.isArray(data.days) && cmp.current_kg && cmp.previous_kg ? <PeriodChart c={cmp} days={data.days} />
            : <p className="text-[13px] text-[var(--sd-muted)]">No milk to compare yet.</p>}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>When the cows give most</CardTitle>
          <CardDescription>Saleable milk by session of the day, averaged over the days that session was milked.</CardDescription>
        </CardHeader>
        <CardContent>
          {!data ? null
            : data.session_split?.sessions?.length ? <SessionBars sessions={data.session_split.sessions} best={data.session_split.best ?? null} />
            : <p className="text-[13px] text-[var(--sd-muted)]">No milkings by session yet.</p>}
        </CardContent>
      </Card>
    </>
  );
}
