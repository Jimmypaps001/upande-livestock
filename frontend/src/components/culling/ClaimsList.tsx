import { useCallback, useEffect, useMemo, useState } from "react";
import { Notice } from "@/components/feeding/Notice";
import { RefreshButton } from "@/components/RefreshButton";
import { Card, CardContent, CardDescription, CardHeaderRow, CardHeading, CardTitle, CardTools } from "@/components/ui/card";
import { getDisposalClaims, type ClaimRow } from "@/lib/culling";
import { isError } from "@/lib/frappe";

const STATUSES = ["All", "Draft", "Recorded", "Under Assessment", "Approved", "Rejected", "Settled"] as const;

const money = (n: number | null | undefined) => (n == null ? "—" : Number(n).toLocaleString());

/**
 * Every insurance claim raised through the culling flow: ONE list, here on the Culling page.
 * (Last week's separate "Insurance claims" page and "Record a loss" card are folded into this flow.)
 * The claim itself is Upande Asset's; its money (the insurer paying) is Accounts' Payment Entry there.
 */
export function ClaimsList() {
  const [rows, setRows] = useState<ClaimRow[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<(typeof STATUSES)[number]>("All");

  const load = useCallback(async () => {
    setLoading(true);
    const r = await getDisposalClaims();
    setLoading(false);
    if (isError(r)) {
      setFailure(r.error);
      return;
    }
    setFailure(null);
    setRows(r.claims);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const shown = useMemo(
    () => (rows ?? []).filter((r) => status === "All" || r.claim_status === status),
    [rows, status],
  );

  return (
    <Card>
      <CardHeaderRow>
        <CardHeading>
          <CardTitle>Insurance claims</CardTitle>
          <CardDescription>
            Claims raised for insured animals leaving the farm, and where each stands. The accountant raises and
            settles them from the case in the queue.
          </CardDescription>
        </CardHeading>
        <CardTools>
          <RefreshButton onClick={load} loading={loading} label="the claims" />
        </CardTools>
      </CardHeaderRow>
      <CardContent className="flex flex-col gap-3 pt-0">
        {failure && <Notice tone="error">{failure}</Notice>}
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Claim status">
          {STATUSES.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={status === s}
              onClick={() => setStatus(s)}
              className={
                "rounded-full border px-3 py-1 text-[12px] " +
                (status === s ? "border-[var(--sd-ink)] bg-[var(--sd-card)] font-medium" : "border-[var(--sd-line)]")
              }
            >
              {s}
            </button>
          ))}
        </div>
        {rows && shown.length === 0 && <p className="text-[13px] text-[var(--sd-muted)]">No claims to show.</p>}
        {shown.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12.5px]">
              <thead className="text-[var(--sd-muted)]">
                <tr>
                  {["Claim", "Animal", "Route", "Case", "Status", "Insured", "Claimed", "Approved", "Received", "Papers missing"].map((h) => (
                    <th key={h} className="px-2 py-1.5 font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.case} className="border-t border-[var(--sd-line)]">
                    <td className="px-2 py-1.5">
                      <a className="underline" href={`/app/insurance-claim/${encodeURIComponent(r.claim)}`}>
                        {r.claim}
                      </a>
                    </td>
                    <td className="px-2 py-1.5">{r.animal_name || r.animal}</td>
                    <td className="px-2 py-1.5">{r.salvage ? "Salvaged (Impairment)" : r.loss_treatment}</td>
                    <td className="px-2 py-1.5">{r.status}</td>
                    <td className="px-2 py-1.5">{r.claim_status}</td>
                    <td className="px-2 py-1.5">{money(r.sum_insured)}</td>
                    <td className="px-2 py-1.5">{money(r.amount_claimed)}</td>
                    <td className="px-2 py-1.5">{money(r.amount_approved)}</td>
                    <td className="px-2 py-1.5">{money(r.amount_received)}</td>
                    <td className="px-2 py-1.5">{r.missing_documents.join(", ") || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
