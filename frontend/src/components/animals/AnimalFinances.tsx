import { useCallback, useEffect, useState } from "react";
import { Notice } from "@/components/feeding/Notice";
import { Figure, FigureRow } from "@/components/Figure";
import { RefreshButton } from "@/components/RefreshButton";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Axes, HEIGHT, PAD, Pill, shortDay, useWidth } from "@/components/milking/MilkCharts";
import { getAnimalFinances, getAnimalMilk, PERIODS, type AnimalFinances as Money, type AnimalMilk, type Basis } from "@/lib/animal-money";
import { isError } from "@/lib/frappe";
import { niceRange } from "@/lib/milk-charts";
import { cn, fmt } from "@/lib/utils";

/** Says whether a figure was recorded for this animal or worked out from her herd. */
export function BasisTag({ kind }: { kind: Basis }) {
  return (
    <span
      data-testid={`basis-${kind.toLowerCase()}`}
      title={kind === "Derived" ? "Worked out by sharing the herd's figure among the animals" : "Recorded against this animal"}
      className={cn(
        "rounded px-1.5 py-0.5 text-[10.5px] font-semibold uppercase tracking-wide",
        kind === "Derived" ? "bg-amber-100 text-amber-900" : "bg-emerald-100 text-emerald-900",
      )}
    >
      {kind}
    </span>
  );
}

const INCOME = "var(--sd-data-green)";
const COST = "var(--sd-data-pink)";

/** Cost against output per day: two lines on one axis. */
function CostVsOutput({ rows }: { rows: Money["by_day"] }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const days = rows.map((r) => r.date);
  const plotW = width - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const max = Math.max(1, ...rows.flatMap((r) => [r.income, r.cost]));
  const [, hi, step] = niceRange(0, max);
  const x = (i: number) => PAD.left + (days.length <= 1 ? plotW / 2 : (i / (days.length - 1)) * plotW);
  const y = (v: number) => PAD.top + plotH - (v / (hi || 1)) * plotH;
  const line = (key: "income" | "cost") => rows.map((r, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(r[key]).toFixed(1)}`).join(" ");
  const ticks: number[] = [];
  for (let v = 0; v <= hi + step / 2; v += step) ticks.push(Number(v.toFixed(6)));
  function onMove(e: React.MouseEvent<SVGRectElement>) {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / (box.width || 1)) * plotW;
    setHover(Math.min(days.length - 1, Math.max(0, Math.round((px / (plotW || 1)) * (days.length - 1)))));
  }
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex gap-5 text-[12.5px]" aria-label="Series">
        <li className="flex items-center gap-2"><span aria-hidden className="h-[2px] w-4" style={{ background: INCOME }} />Income (derived)</li>
        <li className="flex items-center gap-2"><span aria-hidden className="h-[2px] w-4" style={{ background: COST }} />Cost</li>
      </ul>
      <div ref={ref} className="relative w-full">
        <svg width={width} height={HEIGHT} role="img" aria-label="Cost and income per day" className="block">
          <Axes width={width} ticks={ticks} y={y} days={days} plotW={plotW} plotH={plotH} fmt={(t) => String(Math.round(t))} />
          <path d={line("income")} fill="none" stroke={INCOME} strokeWidth={2} strokeLinejoin="round" />
          <path d={line("cost")} fill="none" stroke={COST} strokeWidth={2} strokeLinejoin="round" />
          <rect x={PAD.left} y={PAD.top} width={Math.max(plotW, 1)} height={plotH} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHover(null)} />
        </svg>
        {hover != null && (
          <div role="tooltip" className="pointer-events-none absolute top-2 z-10 rounded-md border border-[var(--sd-line)] bg-[var(--sd-card)] px-3 py-2 text-[12px] shadow-[var(--sd-shadow-2)]"
            style={{ left: Math.min(Math.max(x(hover) + 12, 0), width - 190) }}>
            <div className="font-medium">{shortDay(days[hover])}</div>
            <div className="flex justify-between gap-4"><span>Income</span><span className="tabular-nums">{fmt(rows[hover].income)}</span></div>
            <div className="flex justify-between gap-4"><span>Cost</span><span className="tabular-nums">{fmt(rows[hover].cost)}</span></div>
          </div>
        )}
      </div>
    </div>
  );
}

/** The animal's money: totals, per-day cost against output, and where the cost went. */
export function AnimalFinances({ animal }: { animal: string }) {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Money | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    setData(null);
    const r = await getAnimalFinances(animal, days);
    if (isError(r)) setError(r.error);
    else if (!r.totals) setError("Her finances could not be read.");
    else { setError(""); setData(r); }
    setBusy(false);
  }, [animal, days]);
  useEffect(() => { void load(); }, [load]);

  const t = data?.totals;
  const cur = data?.currency ?? "";
  return (
    <Card data-testid="animal-finances">
      <CardHeader>
        <CardTitle>Finances</CardTitle>
        <CardDescription>
          What she cost and what she earned. Shared figures are Derived; what was recorded for her alone is Actual.
        </CardDescription>
        <div className="flex flex-wrap items-center gap-2 pt-2" role="group" aria-label="Period">
          {PERIODS.map((p) => (
            <Pill key={p.days} on={days === p.days} onClick={() => setDays(p.days)}>{p.label}</Pill>
          ))}
          <RefreshButton onClick={load} loading={busy} label="her finances" />
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {error ? <Notice tone="error">{error}</Notice> : (
          <>
            <FigureRow>
              <Figure loading={!t} label="Income" value={fmt(t?.income ?? 0)} unit={cur} hint={data && !data.earns_milk_income ? "not a milking cow" : "milk, shared by cows milked"} />
              <Figure loading={!t} label="Costs" value={fmt(t?.cost ?? 0)} unit={cur} hint={t ? `${fmt(t.actual_cost)} actual, ${fmt(t.derived_cost)} derived` : undefined} />
              <Figure loading={!t} label="Net" value={fmt(t?.net ?? 0)} unit={cur} />
              <Figure loading={!t} label="Per day" value={t ? `${fmt(t.income_per_day)} / ${fmt(t.cost_per_day)}` : "—"} hint="income / cost" />
            </FigureRow>
            {data && (
              <p className="flex flex-wrap items-center gap-2 text-[12px] text-[var(--sd-muted)]">
                <BasisTag kind="Derived" /> milk income and herd costs shared among {data.head_count} in {data.herd ?? "her herd"}
                <BasisTag kind="Actual" /> treatments, doses and calf milk given to her
              </p>
            )}
            {data && data.by_day.length > 0 && <CostVsOutput rows={data.by_day} />}
            {data && (
              <div className="overflow-x-auto">
                <table className="w-full text-[13px]" aria-label="Costs by category">
                  <thead><tr className="text-left text-[11px] uppercase text-[var(--sd-quiet)]"><th className="py-1">Category</th><th>Basis</th><th className="text-right">Amount</th></tr></thead>
                  <tbody>
                    {data.by_category.length === 0 && <tr><td colSpan={3} className="py-2 text-[var(--sd-muted)]">No costs recorded in this period.</td></tr>}
                    {data.by_category.map((c) => (
                      <tr key={c.category + c.kind} className="border-t border-[var(--sd-line)]">
                        <td className="py-1.5">{c.category}</td>
                        <td><BasisTag kind={c.kind} /></td>
                        <td className="text-right tabular-nums">{fmt(c.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

/** Her milk over time: the herd's yield over cows milked until her own is recorded. */
export function AnimalMilkChart({ animal }: { animal: string }) {
  const [days, setDays] = useState(90);
  const [data, setData] = useState<AnimalMilk | null>(null);
  const [error, setError] = useState("");
  const [ref, width] = useWidth();

  useEffect(() => {
    let live = true;
    setData(null);
    void getAnimalMilk(animal, days).then((r) => {
      if (!live) return;
      if (isError(r)) setError(r.error);
      else if (!Array.isArray(r.points)) setError("Her milk could not be read.");
      else { setError(""); setData(r); }
    });
    return () => { live = false; };
  }, [animal, days]);

  const pts = data?.points ?? [];
  const labels = pts.map((p) => p.date);
  const plotW = width - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const [, hi, step] = niceRange(0, Math.max(1, ...pts.map((p) => p.kg)));
  const x = (i: number) => PAD.left + (pts.length <= 1 ? plotW / 2 : (i / (pts.length - 1)) * plotW);
  const y = (v: number) => PAD.top + plotH - (v / (hi || 1)) * plotH;
  const ticks: number[] = [];
  for (let v = 0; v <= hi + step / 2; v += step) ticks.push(Number(v.toFixed(6)));
  const path = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.kg).toFixed(1)}`).join(" ");

  return (
    <Card data-testid="animal-milk-chart">
      <CardHeader>
        <CardTitle>Milk over time</CardTitle>
        <CardDescription>
          Kilograms a day. Until each cow is weighed these are Derived: the herd's yield over the cows milked.
        </CardDescription>
        <div className="flex gap-2 pt-2" role="group" aria-label="Period">
          {PERIODS.map((p) => <Pill key={p.days} on={days === p.days} onClick={() => setDays(p.days)}>{p.label}</Pill>)}
        </div>
      </CardHeader>
      <CardContent>
        {error ? <Notice tone="error">{error}</Notice>
          : !data ? <p className="text-[13px] text-[var(--sd-muted)]">Looking…</p>
          : pts.length === 0 ? <p className="text-[13px] text-[var(--sd-muted)]">{data.milked ? "No milkings recorded in this period." : "She is not in a milking herd."}</p>
          : (
            <div ref={ref} className="w-full">
              <svg width={width} height={HEIGHT} role="img" aria-label="Milk per day for this animal" className="block">
                <Axes width={width} ticks={ticks} y={y} days={labels} plotW={plotW} plotH={plotH} fmt={(t) => (step < 1 ? t.toFixed(1) : String(Math.round(t)))} />
                <path d={path} fill="none" stroke="var(--sd-data-indigo)" strokeWidth={2} strokeLinejoin="round" />
                {pts.map((p, i) => (
                  <circle key={p.date} cx={x(i)} cy={y(p.kg)} r={3} data-source={p.source}
                    fill={p.source === "actual" ? "var(--sd-data-indigo)" : "var(--sd-card)"} stroke="var(--sd-data-indigo)" strokeWidth={1.5}>
                    <title>{`${p.date}: ${p.kg} kg (${p.source})`}</title>
                  </circle>
                ))}
              </svg>
              <p className="flex items-center gap-2 text-[12px] text-[var(--sd-muted)]">
                <BasisTag kind="Derived" /> hollow points. <BasisTag kind="Actual" /> filled points, when her own yield is recorded.
              </p>
            </div>
          )}
      </CardContent>
    </Card>
  );
}
