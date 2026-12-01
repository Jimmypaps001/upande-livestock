import { useCallback, useEffect, useMemo, useState } from "react";
import { MilkChart, MILK_CHART_HEIGHT } from "@/components/dashboard/MilkChart";
import { MilkComparisonCards } from "@/components/milking/MilkComparison";
import { ChartSkeleton } from "@/components/Loading";
import { ProjectionBody } from "@/pages/Projection";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CostPanel } from "@/components/costing/CostPanel";
import { Figure, FigureRow } from "@/components/Figure";
import { Notice } from "@/components/feeding/Notice";
import { BackdateNeededBanner } from "@/components/BackdateNeeded";
import { GallagherDrop } from "@/components/weights/GallagherImport";
import { Page, PageHeading } from "@/components/PageShell";
import { RefreshButton } from "@/components/RefreshButton";
import { HEADER_PILL } from "@/components/header-controls";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardHeaderRow,
  CardHeading,
  CardTitle,
  CardTools,
} from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { can } from "@/lib/can";
import { isError } from "@/lib/frappe";
import { formatWeight, getBeefDashboard, type BeefDashboard } from "@/lib/performance";
import {
  ALL_HERDS,
  dailySeries,
  getProduction,
  perCow,
  type ProductionPayload,
} from "@/lib/production";
import { fmt } from "@/lib/utils";

const WINDOWS = [
  { days: 14, label: "Last 14 days" },
  { days: 30, label: "Last 30 days" },
  { days: 90, label: "Last 90 days" },
  { days: 0, label: "Everything recorded" },
] as const;

/**
 * Milk production over time.
 *
 * The chart is the page: one line, litres — kilograms, on this farm — against
 * the day they were recorded. Everything else on the page exists to say what
 * that line is made of.
 *
 * The figures under it are the endpoint's own 30-day rollup, not a re-sum of
 * the visible window, so they do not change when the window does. They are
 * labelled as 30-day for exactly that reason.
 *
 * The "Herds & gain" tab (beef module) carries the Gallagher weigh-scale drop,
 * the beef figures per herd and what an animal costs a day.
 */
export function Dashboard() {
  // FARM-TYPE: a farm without the dairy module has no milk to chart; it gets the
  // beef dashboard (herds and gain, costs, feed projection) as one page, untabbed.
  return can.module("dairy") ? <DairyDashboard /> : <BeefDashboard />;
}

function BeefDashboard() {
  return (
    <Page>
      <PageHeading eyebrow="Upande Livestock · Dashboard" title="Dashboard">
        How the herds stand, and what it will take to keep them fed.
      </PageHeading>

      {/* History the farm still owes: animals in a herd their records do not support. */}
      <BackdateNeededBanner />

      <GallagherDrop />

      <BeefTiles />

      <CostPanel />

      <ProjectionBody />
    </Page>
  );
}

function DairyDashboard() {
  const [data, setData] = useState<ProductionPayload | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [herd, setHerd] = useState<string>(ALL_HERDS);
  const [days, setDays] = useState<number>(30);

  async function load() {
    setLoading(true);
    const r = await getProduction();
    setLoading(false);
    if (isError(r)) {
      setData(null);
      setFailure(r.error);
      return;
    }
    setFailure(null);
    setData(r);
  }

  useEffect(() => {
    load();
  }, []);

  const points = useMemo(
    () => dailySeries(data?.rows || [], { herd, days }),
    [data, herd, days],
  );

  const windowTotal = points.reduce((s, p) => s + p.net_kg, 0);
  const best = points.reduce<null | (typeof points)[number]>(
    (b, p) => (!b || p.net_kg > b.net_kg ? p : b),
    null,
  );
  const latest = points.length ? points[points.length - 1] : null;
  const latestPerCow = latest ? perCow(latest) : null;
  const summary = data?.summary || {};
  const herds = data?.filters?.herds || [];
  const showBeef = can.module("beef");

  return (
    <Page>
      <PageHeading eyebrow="Upande Livestock · Dashboard" title="Milk production">
        Every Milk Recording, folded into one point per day. The farm milks twice, so a
        day is the sum of its sessions. Quantities are kilograms — the unit every Milk
        Recording is written in.
      </PageHeading>

      {failure && <Notice tone="error">{failure}</Notice>}

      {/* History the farm still owes: animals in a herd their records do not support. */}
      <BackdateNeededBanner />

      {/* Milk and feed are the same question asked from two ends — what the
          herd produced, and what it will take to keep producing it — so they
          are two tabs of one dashboard rather than two entries in a sidebar. */}
      <Tabs defaultValue="milk">
        <TabsList>
          <TabsTrigger value="milk">Milk production</TabsTrigger>
          {/* FARM-TYPE: the beef figures (head, weight, gain, weighings due) sit
              behind the placeholder `beef` module, on unless switched off. */}
          {showBeef && <TabsTrigger value="beef">Herds &amp; gain</TabsTrigger>}
          <TabsTrigger value="feed">Feed projection</TabsTrigger>
        </TabsList>

        <TabsContent value="milk" className="flex flex-col gap-5 pt-5">
      <Card>
        <CardHeaderRow>
          <CardHeading>
            <CardTitle>Net milk against date</CardTitle>
            <CardDescription>
              Net is what was sellable — total yield less anything discarded. Hover a
              point for the day's figure.
            </CardDescription>
          </CardHeading>
          <CardTools>
            <Select value={herd} onValueChange={setHerd}>
              <SelectTrigger id="dash-herd" aria-label="Herd" className={HEADER_PILL}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL_HERDS}>Every herd</SelectItem>
                {herds.map((h) => (
                  <SelectItem key={h} value={h}>
                    {h}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={String(days)} onValueChange={(v) => setDays(Number(v))}>
              <SelectTrigger id="dash-window" aria-label="Window" className={HEADER_PILL}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {WINDOWS.map((w) => (
                  <SelectItem key={w.days} value={String(w.days)}>
                    {w.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <RefreshButton onClick={load} loading={loading} label="the recordings" />
          </CardTools>
        </CardHeaderRow>
        <CardContent className="flex flex-col gap-5">
          {loading && !points.length ? (
            <ChartSkeleton height={MILK_CHART_HEIGHT} />
          ) : (
            <MilkChart points={points} />
          )}
          <FigureRow>
            <Figure
              loading={loading && !data} label="In this window"
              value={fmt(windowTotal)}
              unit="kg"
              hint={`${points.length} day${points.length === 1 ? "" : "s"} recorded`}
            />
            <Figure
              loading={loading && !data} label="Last recorded day"
              value={latest ? fmt(latest.net_kg) : "—"}
              unit="kg"
              hint={latest ? latest.date : undefined}
            />
            <Figure
              loading={loading && !data} label="Best day"
              value={best ? fmt(best.net_kg) : "—"}
              unit="kg"
              hint={best ? best.date : undefined}
            />
            <Figure
              loading={loading && !data} label="Per cow, last day"
              value={latestPerCow == null ? "—" : fmt(latestPerCow)}
              unit="kg"
              hint={latest && latest.cows ? `${latest.cows} cows milked` : undefined}
            />
          </FigureRow>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>The last 30 days</CardTitle>
          <CardDescription>
            The endpoint's own rollup across every herd. It does not follow the filters
            above.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-5">
          <FigureRow>
            <Figure loading={loading && !data} label="Net milk" value={fmt(summary.net_kg)} unit="kg" />
            <Figure loading={loading && !data} label="Discarded" value={fmt(summary.discarded_kg)} unit="kg" />
            <Figure loading={loading && !data} label="Revenue" value={fmt(summary.revenue)} unit="KES" />
            <Figure
              loading={loading && !data} label="Recordings"
              value={String(summary.records ?? 0)}
              hint="milking sessions filed"
            />
          </FigureRow>
          <FigureRow>
            <Figure loading={loading && !data} label="Average protein" value={fmt(summary.avg_protein)} unit="%" />
            <Figure
              loading={loading && !data} label="Average bulk SCC"
              value={fmt(summary.avg_scc)}
              unit="×1000 cells/ml"
            />
          </FigureRow>
        </CardContent>
      </Card>

      <MilkComparisonCards />
        </TabsContent>

        {showBeef && (
          <TabsContent value="beef" className="flex flex-col gap-5 pt-5">
            <GallagherDrop />
            <BeefTiles />
            <CostPanel />
          </TabsContent>
        )}

        <TabsContent value="feed" className="flex flex-col gap-5 pt-5">
          <ProjectionBody />
        </TabsContent>
      </Tabs>
    </Page>
  );
}

/**
 * The beef figures: head count, average weight and average daily gain for each
 * herd, then what needs doing (weighings late, animals due to change band,
 * animals ready to leave). From the Mutara beef dashboard.
 */
function BeefTiles() {
  const [beef, setBeef] = useState<BeefDashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    const r = await getBeefDashboard();
    setLoading(false);
    if (isError(r)) {
      setFailure(r.error);
      return;
    }
    setFailure(null);
    setBeef(r.beef || null);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const waiting = loading && !beef;
  const herds = beef?.herds || [];
  const dash = (n: number | undefined) => (beef ? String(n ?? 0) : "—");

  return (
    <Card>
      <CardHeaderRow>
        <CardHeading>
          <CardTitle>Beef herds</CardTitle>
          <CardDescription>
            Head, average weight and average daily gain for each herd, and the work the
            weights are asking for.
          </CardDescription>
        </CardHeading>
        <CardTools>
          <RefreshButton onClick={load} loading={loading} label="the beef figures" />
        </CardTools>
      </CardHeaderRow>
      <CardContent className="flex flex-col gap-4">
        {failure && <Notice tone="error">{failure}</Notice>}

        <FigureRow>
          <Figure
            label="Weighings overdue"
            value={dash(beef?.weighings_overdue)}
            hint="past the monthly interval and grace"
            loading={waiting}
          />
          <Figure
            label="Band moves due"
            value={dash(beef?.band_moves_due)}
            hint="outside their herd's weight band"
            loading={waiting}
          />
          <Figure
            label="Ready for exit"
            value={dash(beef?.ready_for_exit)}
            hint="above the top band"
            loading={waiting}
          />
        </FigureRow>

        {!waiting && beef && herds.length === 0 && (
          <p className="text-[13px] text-[var(--sd-muted)]">
            No fattening, breeding or calf herds yet. Set a herd's class on the Herds
            page.
          </p>
        )}

        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {waiting &&
            [0, 1, 2].map((i) => (
              <div key={i} className="rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] p-1">
                <Figure label="Herd" value="—" loading />
              </div>
            ))}
          {herds.map((h) => (
            <div
              key={h.herd}
              className="rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] px-1 py-1 shadow-[var(--sd-shadow-inset)]"
            >
              <p className="px-5 pt-3 text-[13px] font-medium text-[var(--sd-ink)]">
                {h.herd}
                <span className="ml-2 text-[11px] font-normal text-[var(--sd-quiet)]">
                  {h.herd_class}
                </span>
              </p>
              <div className="grid grid-cols-3">
                <Figure label="Head" value={String(h.head_count)} />
                <Figure label="Avg weight" value={formatWeight(h.avg_weight_kg)} />
                <Figure
                  label="Avg gain"
                  value={h.avg_adg_kg == null ? "—" : h.avg_adg_kg.toFixed(2)}
                  unit="kg/d"
                />
              </div>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
