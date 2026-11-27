import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { CaseTrail } from "@/components/culling/CaseTrail";
import { SignaturePad } from "@/components/culling/SignaturePad";
import { Notice } from "@/components/feeding/Notice";
import { Page, PageHeading } from "@/components/PageShell";
import { RefreshButton } from "@/components/RefreshButton";
import { RowsSkeleton } from "@/components/Loading";
import { useToast } from "@/components/Toast";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeaderRow, CardHeading, CardTitle, CardTools } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { can } from "@/lib/can";
import {
  ceoApproveCull,
  ceoApproveValue,
  getCeoApprovals,
  rejectCull,
  signDisposalForm,
  type ApprovalAction,
  type ApprovalItem,
} from "@/lib/culling";
import { isError } from "@/lib/frappe";
import { fmt } from "@/lib/utils";

const HEADINGS: Record<ApprovalAction, { title: string; blurb: string }> = {
  approve_cull: {
    title: "Proposed for culling",
    blurb: "Confirm each animal before the vet is asked and a buyer is looked for.",
  },
  approve_value: {
    title: "Sale value to approve",
    blurb: "The invoice cannot be finalised until you approve the price.",
  },
  sign_form: {
    title: "Sign disposal form",
    blurb: "Paid and ready. Your signature sends the animal to the Culled herd for good.",
  },
};

const ORDER: ApprovalAction[] = ["approve_cull", "approve_value", "sign_form"];

/**
 * The Livestock CEO's queue: animals proposed for culling, sale values to approve, and
 * disposal forms to sign. Everything the CEO needs to decide is on the row: photo, key
 * stats, daily cost against daily output, and the trail so far.
 */
export function Approvals() {
  const [items, setItems] = useState<ApprovalItem[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const toast = useToast();

  const load = useCallback(async () => {
    setLoading(true);
    const r = await getCeoApprovals();
    setLoading(false);
    if (isError(r)) {
      setFailure(r.error);
      return;
    }
    setFailure(null);
    setItems(r.items);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const mayAct = can.flag("cull_ceo");

  return (
    <Page>
      <PageHeading eyebrow="Upande Livestock · Herd" title="Approvals">
        Animals proposed for culling, sale values to approve, and disposal forms waiting for your signature.
      </PageHeading>
      {failure && <Notice tone="error">{failure}</Notice>}
      <div className="flex justify-end">
        <RefreshButton onClick={load} loading={loading} label="the approvals" />
      </div>
      {!items ? (
        <RowsSkeleton rows={3} />
      ) : (
        ORDER.map((action) => {
          const rows = items.filter((i) => i.action === action);
          return (
            <Card key={action}>
              <CardHeaderRow>
                <CardHeading>
                  <CardTitle>
                    {HEADINGS[action].title}
                    {rows.length ? ` (${rows.length})` : ""}
                  </CardTitle>
                  <CardDescription>{HEADINGS[action].blurb}</CardDescription>
                </CardHeading>
                <CardTools />
              </CardHeaderRow>
              <CardContent className="flex flex-col gap-2 pt-0">
                {!rows.length && <p className="text-[13px] text-[var(--sd-muted)]">Nothing waiting.</p>}
                {rows.map((item) => (
                  <Row
                    key={item.name}
                    item={item}
                    expanded={open === item.name}
                    onToggle={() => setOpen(open === item.name ? null : item.name)}
                    mayAct={mayAct}
                    done={(m) => {
                      toast(m);
                      void load();
                    }}
                    fail={(m) => toast(m, "error")}
                  />
                ))}
              </CardContent>
            </Card>
          );
        })
      )}
    </Page>
  );
}

function Row({
  item,
  expanded,
  onToggle,
  mayAct,
  done,
  fail,
}: {
  item: ApprovalItem;
  expanded: boolean;
  onToggle: () => void;
  mayAct: boolean;
  done: (message: string) => void;
  fail: (message: string) => void;
}) {
  const s = item.stats;
  const f = s.finance;
  const [reason, setReason] = useState("");
  const [signature, setSignature] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(fn: () => Promise<{ error?: string } | object>, said: string) {
    setBusy(true);
    const r = (await fn()) as { error?: string };
    setBusy(false);
    if (isError(r)) fail(r.error);
    else done(said);
  }

  return (
    <div className="rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] shadow-[var(--sd-shadow-inset)]" data-testid="approval-row">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={expanded}
        className="flex w-full items-center gap-3 px-3.5 py-3 text-left"
      >
        {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="truncate text-[13px] font-medium text-[var(--sd-ink)]">{s.name}</span>
          <span className="text-[11.5px] text-[var(--sd-muted)]">
            {s.herd || "no herd"} · {s.lactation_status}
          </span>
        </span>
        {item.action !== "approve_cull" && item.invoice && (
          <span className="text-[12px] tabular-nums text-[var(--sd-muted)]">{fmt(item.invoice.grand_total)}</span>
        )}
      </button>

      {expanded && (
        <div className="flex flex-col gap-4 border-t border-[var(--sd-line)] px-3.5 py-4">
          <div className="flex flex-wrap gap-4">
            {s.photo ? (
              <img src={s.photo} alt={s.name} className="h-28 w-28 rounded-[var(--sd-radius-lg)] object-cover" />
            ) : (
              <div className="flex h-28 w-28 items-center justify-center rounded-[var(--sd-radius-lg)] bg-white text-[11px] text-[var(--sd-quiet)]">
                No photo
              </div>
            )}
            <dl className="grid flex-1 grid-cols-2 gap-x-6 gap-y-1 text-[12.5px] sm:grid-cols-3">
              <Stat label="Age" value={s.age_years == null ? "—" : `${s.age_years} yrs`} />
              <Stat label="Lactation" value={s.lactation_status} />
              <Stat label="Yield" value={s.lactation_avg_yield} />
              <Stat label="Weekly yield" value={s.weekly_avg_yield} />
              <Stat label="Repro status" value={s.repro_status || "—"} />
              <Stat label="Health" value={s.health} />
              <Stat label="Burn / tag" value={`${s.burn_number} / ${s.ear_tag}`} />
            </dl>
          </div>

          <div className="rounded-[var(--sd-radius-lg)] bg-white px-3.5 py-3 text-[12.5px]">
            <p className="mb-1 font-medium text-[var(--sd-ink)]">Daily cost against daily output</p>
            <p>
              Cost {f.cost_per_day == null ? "n/a" : fmt(f.cost_per_day)} · Output{" "}
              {f.output_per_day == null ? "n/a" : fmt(f.output_per_day)}
              {f.net_per_day == null ? "" : ` · Net ${fmt(f.net_per_day)}`} per day
            </p>
            <ul className="mt-1 text-[var(--sd-muted)]">
              {f.breakdown.map((b) => (
                <li key={b.label}>
                  {b.label}: {fmt(b.value)} {b.unit}
                </li>
              ))}
            </ul>
            <p className="mt-1 text-[11px] text-[var(--sd-quiet)]">{f.basis}</p>
          </div>

          {item.reason && <p className="text-[12.5px] text-[var(--sd-muted)]">Reason: {item.reason}</p>}
          <CaseTrail steps={item.trail} />

          {item.action !== "approve_cull" && item.flow === "Claim" && !item.sales_invoice && (
            <p className="text-[12.5px]" data-testid="claim-record-line">
              Insurance disposal: the insurer has decided the claim. Nothing is sold, so there is no delivery note;
              you sign the disposal record itself.
            </p>
          )}
          {item.action !== "approve_cull" && !(item.flow === "Claim" && !item.sales_invoice) && (
            <p className="text-[12.5px]">
              Buyer {item.buyer_name || "—"} · invoice {item.sales_invoice} ·{" "}
              {item.invoice?.paid ? "paid" : (item.invoice?.status ?? "draft").toLowerCase()}
              {item.delivery_note ? ` · delivery note ${item.delivery_note}` : ""}
            </p>
          )}

          {mayAct && (
            <div className="flex flex-col gap-3">
              {item.action === "sign_form" && (
                <SignaturePad label="Director / CEO signature" onChange={setSignature} />
              )}
              <div className="flex flex-wrap gap-2">
                {item.action === "approve_cull" && (
                  <Button
                    disabled={busy}
                    onClick={() => run(() => ceoApproveCull(item.name), `${s.name} is approved for culling.`)}
                  >
                    Confirm &amp; approve for culling
                  </Button>
                )}
                {item.action === "approve_value" && (
                  <Button
                    disabled={busy}
                    onClick={() => run(() => ceoApproveValue(item.name), "The sale value is approved.")}
                  >
                    Approve sale value
                  </Button>
                )}
                {item.action === "sign_form" && (
                  <Button
                    disabled={busy || !signature}
                    onClick={() =>
                      run(() => signDisposalForm(item.name, signature), `${s.name} has left the farm and her herd.`)
                    }
                  >
                    {item.flow === "Claim" && !item.has_delivery_note ? "Sign disposal record" : "Sign disposal form"}
                  </Button>
                )}
                {item.action !== "sign_form" && (
                  <Button
                    variant="outline"
                    disabled={busy || !reason.trim()}
                    onClick={() => run(() => rejectCull(item.name, reason), "The case is refused.")}
                  >
                    Reject
                  </Button>
                )}
              </div>
              {item.action !== "sign_form" && (
                <div className="flex flex-col gap-1.5">
                  <Label htmlFor={`rej-${item.name}`}>Reason, if rejecting</Label>
                  <Textarea id={`rej-${item.name}`} value={reason} onChange={(e) => setReason(e.target.value)} />
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col">
      <dt className="text-[11px] uppercase tracking-wide text-[var(--sd-quiet)]">{label}</dt>
      <dd className="text-[var(--sd-ink)]">{value}</dd>
    </div>
  );
}
