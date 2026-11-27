import { useCallback, useEffect, useMemo, useState } from "react";
import { Notice } from "@/components/feeding/Notice";
import { CoverDialog } from "@/components/animals/CoverDialog";
import { PolicyDocumentDialog } from "@/components/animals/PolicyDocumentDialog";
import { Page, PageHeading } from "@/components/PageShell";
import { RefreshButton } from "@/components/RefreshButton";
import { Button } from "@/components/ui/button";
import { canEnterCover } from "@/components/animals/CoverDialog";
import { isError } from "@/lib/frappe";
import { getInsuranceOverview, type InsuranceRow, type InsuranceStats, type PolicyDocument } from "@/lib/insurance";

export const FILTERS = [
  { key: "all", label: "All" },
  { key: "insured", label: "Insured" },
  { key: "not", label: "Not insured" },
  { key: "expiring", label: "Expiring" },
  { key: "claimed", label: "Claimed" },
  { key: "left", label: "Left the farm" },
] as const;
export const PAGE = 50;
type FilterKey = (typeof FILTERS)[number]["key"];

export function matches(r: InsuranceRow, f: FilterKey): boolean {
  if (f === "left") return r.retired;
  if (r.retired) return false; // off the farm: only under "Left the farm"
  if (f === "insured") return r.state === "insured" || r.state === "expiring";
  if (f === "not") return !r.retired && (r.state === "none" || r.state === "expired");
  if (f === "expiring") return r.state === "expiring";
  if (f === "claimed") return r.claims > 0;
  return true;
}

const money = (n: number | null | undefined) => (n == null ? "—" : Number(n).toLocaleString());
const LABEL: Record<string, string> = { insured: "Insured", expiring: "Expiring", expired: "Expired", none: "Not insured", no_asset: "No asset" };

function Tile({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-[var(--sd-radius-card)] border border-[var(--sd-line)] p-3" data-testid={`stat-${label}`}>
      <p className="text-[10px] font-medium uppercase tracking-[0.13em] text-[var(--sd-quiet)]">{label}</p>
      <p className="text-[22px] font-semibold tabular-nums">{value}</p>
      {hint && <p className="text-[11px] text-[var(--sd-muted)]">{hint}</p>}
    </div>
  );
}

/** Insurance cover of the herd, read from Upande Asset: stats, who is covered, and entering cover. */
export function Insurance() {
  const [rows, setRows] = useState<InsuranceRow[] | null>(null);
  const [stats, setStats] = useState<InsuranceStats | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<FilterKey>("all");
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [picked, setPicked] = useState<string[]>([]);
  const [dialog, setDialog] = useState<{ animals: string[]; readOnly?: boolean } | null>(null);
  const [viewing, setViewing] = useState<PolicyDocument | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    const r = await getInsuranceOverview();
    setLoading(false);
    if (isError(r)) {
      setFailure(r.error);
      return;
    }
    setFailure(r.available ? null : "Upande Asset's insurance is not installed on this site.");
    setRows(r.rows);
    setStats(r.stats);
    setPicked([]);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const shown = useMemo(() => {
    const t = q.trim().toLowerCase();
    return (rows ?? []).filter((r) => matches(r, filter) && (!t || `${r.id} ${r.name} ${r.herd} ${r.policyNumber ?? ""}`.toLowerCase().includes(t)));
  }, [rows, filter, q]);

  useEffect(() => setLimit(PAGE), [filter, q]);
  const visible = useMemo(() => shown.slice(0, limit), [shown, limit]);
  const open = (r: InsuranceRow) => mayEnter && (r.state === "none" || r.state === "expired");
  const mayEnter = canEnterCover();
  const selectable = visible.filter((r) => open(r) && !r.retired && r.asset);
  const toggle = (id: string) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));

  return (
    <Page>
      <PageHeading
        eyebrow="Upande Livestock · Accounts"
        title="Insurance"
        actions={<RefreshButton onClick={load} loading={loading} label="the cover" />}
      >
        Who is under cover, what is running out, and the claims against it. Cover is kept in Upande Asset.
      </PageHeading>
      {failure && <Notice tone="error">{failure}</Notice>}
      {stats && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <Tile label="Insured" value={stats.insured} />
          <Tile label="Not insured" value={stats.notInsured} hint={stats.noAsset ? `${stats.noAsset} not on the asset register` : undefined} />
          <Tile label="Expiring soon" value={stats.expiring} hint={`within ${stats.expiringDays} days`} />
          <Tile label="Premiums" value={money(stats.premiums)} hint={`${stats.policies} running ${stats.policies === 1 ? "policy" : "policies"}`} />
          <Tile label="Claims open" value={stats.claimsOpen} />
          <Tile label="Claims settled" value={stats.claimsSettled} />
          <Tile label="Claimed" value={money(stats.claimedAmount)} />
          <Tile label="Received" value={money(stats.receivedAmount)} />
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Show">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              aria-pressed={filter === f.key}
              onClick={() => setFilter(f.key)}
              className={
                "rounded-full border px-3 py-1 text-[12px] " +
                (filter === f.key ? "border-[var(--sd-ink)] bg-[var(--sd-card)] font-medium" : "border-[var(--sd-line)]")
              }
            >
              {f.label}
            </button>
          ))}
        </div>
        <input
          aria-label="Search animals"
          placeholder="Search animal, herd or policy"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          className="h-8 min-w-48 rounded-md border border-input bg-background px-3 text-sm"
        />
        {mayEnter && (
          <Button className="ml-auto" disabled={picked.length === 0} onClick={() => setDialog({ animals: picked })}>
            {picked.length > 1 ? `Add insurance cover for ${picked.length} selected` : "Add insurance cover for selected"}
          </Button>
        )}
      </div>
      {rows && shown.length === 0 && <p className="text-[13px] text-[var(--sd-muted)]">No animals to show.</p>}
      {shown.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-[12.5px]">
            <thead className="text-[var(--sd-muted)]">
              <tr>
                {mayEnter && <th className="px-2 py-1.5">
                  <input
                    type="checkbox"
                    aria-label="Select all shown"
                    checked={selectable.length > 0 && selectable.every((r) => picked.includes(r.id))}
                    onChange={(e) => setPicked(e.target.checked ? selectable.map((r) => r.id) : [])}
                  />
                </th>}
                {["Animal", "Herd", "Cover", "Insurer · policy", "Ends", "Sum insured", "Claims", ""].map((h) => (
                  <th key={h} className="px-2 py-1.5 font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visible.map((r) => (
                <tr key={r.id} className="border-t border-[var(--sd-line)]" data-testid={`row-${r.id}`}>
                  {mayEnter && (
                    <td className="px-2 py-1.5">
                      {open(r) && !r.retired && r.asset && (
                        <input type="checkbox" aria-label={`Select ${r.id}`} checked={picked.includes(r.id)} onChange={() => toggle(r.id)} />
                      )}
                    </td>
                  )}
                  <td className="px-2 py-1.5">
                    <span className="font-medium">{r.name}</span>
                    <span className="ml-1 text-[var(--sd-quiet)]">{r.id !== r.name ? r.id : ""}</span>
                    {r.retired && <span className="ml-1 text-[var(--sd-quiet)]">(left the farm)</span>}
                  </td>
                  <td className="px-2 py-1.5">{r.herd}</td>
                  <td className="px-2 py-1.5" data-cover={r.state}>{LABEL[r.state]}</td>
                  <td className="px-2 py-1.5">{r.insurer ? `${r.insurer} · ${r.policyNumber ?? r.policy}` : "—"}</td>
                  <td className="px-2 py-1.5">{r.end ?? "—"}{r.state === "expiring" && r.daysLeft != null ? ` (${r.daysLeft}d)` : ""}</td>
                  <td className="px-2 py-1.5 tabular-nums">{money(r.sumInsured)}</td>
                  <td className="px-2 py-1.5 tabular-nums">{r.claims ? `${r.claims} · ${money(r.claimedAmount)}` : "—"}</td>
                  <td className="whitespace-nowrap px-2 py-1.5 text-right">
                    {open(r) && !r.retired && r.asset && (
                      <button className="underline" onClick={() => setDialog({ animals: [r.id] })}>Add insurance cover</button>
                    )}
                    {(r.state === "insured" || r.state === "expiring") && (
                      <button className="mr-3 underline" onClick={() => setDialog({ animals: [r.id], readOnly: true })}>View</button>
                    )}
                    {(r.state === "insured" || r.state === "expiring") && !r.retired && mayEnter && (
                      <button className="underline" onClick={() => setDialog({ animals: [r.id] })}>Edit</button>
                    )}
                    {r.document && (
                      <button className="ml-3 underline" onClick={() => setViewing(r.document)}>View document</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {shown.length > visible.length && (
        <div className="flex items-center gap-3 text-[12.5px] text-[var(--sd-muted)]">
          <span>Showing {visible.length} of {shown.length}</span>
          <Button variant="outline" size="sm" onClick={() => setLimit((l) => l + PAGE)}>Show more</Button>
        </div>
      )}
      {dialog && (
        <CoverDialog
          open
          animals={dialog.animals}
          readOnly={dialog.readOnly}
          onOpenChange={(o) => !o && setDialog(null)}
          onSaved={() => void load()}
        />
      )}
      <PolicyDocumentDialog doc={viewing} onClose={() => setViewing(null)} />
    </Page>
  );
}
