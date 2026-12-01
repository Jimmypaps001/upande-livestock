import { useCallback, useEffect, useState } from "react";
import { BadgeDollarSign, CheckCircle2, ChevronDown, ChevronRight, ExternalLink, PenLine, ShieldCheck, Stethoscope } from "lucide-react";
import { CaseTrail } from "@/components/culling/CaseTrail";
import { SignaturePad } from "@/components/culling/SignaturePad";
import { Notice } from "@/components/feeding/Notice";
import { Page, PageHeading } from "@/components/PageShell";
import { RefreshButton } from "@/components/RefreshButton";
import { useToast } from "@/components/Toast";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeading, CardTitle } from "@/components/ui/card";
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
import { cn, fmt } from "@/lib/utils";

const STEPS: { action: ApprovalAction; title: string; blurb: string; Icon: typeof CheckCircle2 }[] = [
  {
    action: "approve_cull",
    title: "Proposed for culling",
    blurb: "Confirm each animal before the vet is asked and a buyer is looked for.",
    Icon: Stethoscope,
  },
  {
    action: "approve_value",
    title: "Sale value to approve",
    blurb: "The invoice cannot be finalised until you approve the price.",
    Icon: BadgeDollarSign,
  },
  {
    action: "sign_form",
    title: "Signatures",
    blurb: "Paid and ready, or decided by the insurer. Your signature sends the animal off the farm for good.",
    Icon: PenLine,
  },
];

/** "2026-12-01 07:49:58.65" -> "1 Dec 2026, 07:49" (as the farm reads a date). */
export function when(raw?: string | null): string {
  if (!raw) return "";
  const d = new Date(raw.replace(" ", "T"));
  if (Number.isNaN(d.getTime())) return raw.slice(0, 16);
  const date = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return `${date}, ${time}`;
}

/** The money this decision is about, if any: the sale value, the amount paid, the claim or the cover. */
export function valueOf(item: ApprovalItem): { label: string; amount: number } | null {
  if (item.action === "approve_value" && item.invoice) return { label: "Sale value", amount: item.invoice.grand_total };
  if (item.action === "sign_form" && item.invoice?.invoice) return { label: "Sale amount", amount: item.invoice.grand_total };
  if (item.action === "sign_form" && item.claim?.amount_approved != null)
    return { label: "Claim approved", amount: item.claim.amount_approved };
  if (item.flow === "Claim" && item.sum_insured) return { label: "Sum insured", amount: item.sum_insured };
  return null;
}

/**
 * The Livestock CEO's desk: every decision waiting on her, grouped by step (animals proposed
 * for culling, sale values, signatures), one card per animal with what she needs to decide on
 * the card itself: photo and tag, reason, who proposed it and when, the money, the records
 * behind it, and Approve / Reject (a rejection always carries a reason).
 */
export function Approvals() {
  const [items, setItems] = useState<ApprovalItem[] | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const toast = useToast();

  const load = useCallback(async () => {
    setLoading(true);
    const r = await getCeoApprovals();
    setLoading(false);
    if (isError(r)) {
      setFailure(r.error);
      setItems((prev) => prev ?? []);
      return;
    }
    setFailure(null);
    setItems(r.items);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const mayAct = can.flag("cull_ceo");
  const groups = STEPS.map((s) => ({ ...s, rows: (items ?? []).filter((i) => i.action === s.action) }));
  const total = items?.length ?? 0;

  return (
    <Page>
      <PageHeading
        eyebrow="Upande Livestock · Herd"
        title="Approvals"
        actions={<RefreshButton onClick={load} loading={loading} label="the approvals" />}
      >
        Animals proposed for culling, sale values to approve, and disposal forms waiting for your signature.
      </PageHeading>
      {failure && <Notice tone="error">{failure}</Notice>}

      {items === null ? (
        <LoadingCards />
      ) : total === 0 ? (
        !failure && <Empty />
      ) : (
        <>
          <nav aria-label="Waiting for you" className="flex flex-wrap gap-2" data-testid="approval-summary">
            {groups.map(({ action, title, rows, Icon }) => (
              <a
                key={action}
                href={`#approvals-${action}`}
                onClick={(e) => {
                  // Hash routing: scroll to the group without changing the route.
                  e.preventDefault();
                  document.getElementById(`approvals-${action}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                className={cn(
                  "inline-flex items-center gap-2 rounded-[var(--sd-radius-pill)] border border-[var(--sd-line)] px-3 py-1.5 text-[12.5px]",
                  rows.length ? "text-[var(--sd-ink)]" : "pointer-events-none text-[var(--sd-quiet)]",
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {title}
                <span
                  className={cn(
                    "min-w-[1.5rem] rounded-full px-1.5 text-center text-[11px] font-semibold tabular-nums",
                    rows.length ? "bg-[var(--sd-ink)] text-white" : "bg-[var(--sd-bg-soft)] text-[var(--sd-quiet)]",
                  )}
                >
                  {rows.length}
                </span>
              </a>
            ))}
          </nav>
          {groups
            .filter((g) => g.rows.length)
            .map(({ action, title, blurb, rows }) => (
              <section key={action} id={`approvals-${action}`} className="flex scroll-mt-4 flex-col gap-3" aria-label={title}>
                <div>
                  <h2 className="text-[15px] font-semibold text-[var(--sd-ink)]">
                    {title} ({rows.length})
                  </h2>
                  <p className="text-[12.5px] text-[var(--sd-muted)]">{blurb}</p>
                </div>
                <div className="grid gap-3 xl:grid-cols-2">
                  {rows.map((item) => (
                    <ApprovalCard
                      key={item.name}
                      item={item}
                      mayAct={mayAct}
                      done={(m, warn) => {
                        toast(m);
                        if (warn) toast(warn, "warn");
                        void load();
                      }}
                      fail={(m) => toast(m, "error")}
                    />
                  ))}
                </div>
              </section>
            ))}
        </>
      )}
    </Page>
  );
}

function LoadingCards() {
  return (
    <div className="grid gap-3 xl:grid-cols-2" data-testid="approvals-loading" aria-busy="true" aria-label="Loading approvals">
      {[0, 1].map((i) => (
        <Card key={i}>
          <CardContent className="flex gap-4 p-4">
            <div className="h-20 w-20 shrink-0 animate-pulse rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)]" />
            <div className="flex flex-1 flex-col gap-2 pt-1">
              <div className="h-[14px] w-1/3 animate-pulse rounded bg-[var(--sd-bg-soft)]" />
              <div className="h-[12px] w-1/2 animate-pulse rounded bg-[var(--sd-bg-soft)]" />
              <div className="h-[12px] w-3/4 animate-pulse rounded bg-[var(--sd-bg-soft)]" />
            </div>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

function Empty() {
  return (
    <Card data-testid="approvals-empty">
      <CardContent className="flex flex-col items-center gap-2 px-6 py-12 text-center">
        <CheckCircle2 className="h-8 w-8 text-[var(--sd-sev-moderate)]" strokeWidth={1.5} />
        <p className="text-[15px] font-semibold text-[var(--sd-ink)]">Nothing is waiting for you</p>
        <p className="max-w-md text-[12.5px] text-[var(--sd-muted)]">
          When a manager proposes an animal for culling, agrees a sale price, or a disposal form is ready to sign, it
          appears here and you get an email.
        </p>
      </CardContent>
    </Card>
  );
}

function Photo({ src, name }: { src: string | null; name: string }) {
  const [broken, setBroken] = useState(false);
  if (src && !broken)
    return (
      <img
        src={src}
        alt={name}
        onError={() => setBroken(true)}
        className="h-20 w-20 shrink-0 rounded-[var(--sd-radius-lg)] object-cover sm:h-24 sm:w-24"
      />
    );
  const initials = name.replace(/[^A-Za-z0-9 ]/g, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("");
  return (
    <div
      aria-label={`${name}: no photo`}
      className="flex h-20 w-20 shrink-0 flex-col items-center justify-center rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] text-[var(--sd-quiet)] sm:h-24 sm:w-24"
    >
      <span className="text-[18px] font-semibold">{initials.toUpperCase() || "—"}</span>
      <span className="text-[10px]">No photo</span>
    </div>
  );
}

function ApprovalCard({
  item,
  mayAct,
  done,
  fail,
}: {
  item: ApprovalItem;
  mayAct: boolean;
  done: (message: string, warning?: string | null) => void;
  fail: (message: string) => void;
}) {
  const s = item.stats;
  const f = s.finance;
  const [reason, setReason] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const [signature, setSignature] = useState("");
  const [busy, setBusy] = useState(false);
  const [details, setDetails] = useState(false);
  const value = valueOf(item);
  const claimRecord = item.flow === "Claim" && !item.sales_invoice;
  const tag = [s.ear_tag && s.ear_tag !== s.name ? `Tag ${s.ear_tag}` : "", s.burn_number && ![s.name, s.ear_tag].includes(s.burn_number) ? `Book ${s.burn_number}` : ""]
    .filter(Boolean)
    .join(" · ");

  async function run(fn: () => Promise<{ error?: string; mail_warning?: string | null } | object>, said: string) {
    setBusy(true);
    const r = (await fn()) as { error?: string; mail_warning?: string | null };
    setBusy(false);
    if (isError(r)) fail(r.error);
    else done(said, r.mail_warning);
  }

  return (
    <Card data-testid="approval-row" className="flex flex-col">
      <div className="flex flex-wrap items-start gap-x-4 gap-y-2 p-4 sm:p-5">
        <Photo src={s.photo} name={s.name} />
        <CardHeading className="min-w-[10rem] flex-1">
          <CardTitle className="flex flex-wrap items-center gap-2">
            <span className="truncate">{s.name}</span>
            <span
              className={cn(
                "rounded-full px-2 py-0.5 text-[10.5px] font-medium",
                item.flow === "Claim"
                  ? "bg-[rgba(48,96,196,0.09)] text-[#2f5fb3]"
                  : "bg-[var(--sd-bg-soft)] text-[var(--sd-muted)]",
              )}
            >
              {item.flow === "Claim" ? (item.salvage ? "Insurance · salvage sale" : "Insurance disposal") : "Sale"}
            </span>
          </CardTitle>
          <CardDescription>
            {[tag, s.herd || "No herd", s.age_years == null ? "" : `${s.age_years} yrs`].filter(Boolean).join(" · ")}
          </CardDescription>
          {(item.proposed_by || item.proposed_on) && (
            <p className="mt-1 text-[12px] text-[var(--sd-muted)]" data-testid="proposed">
              Proposed by <span className="font-medium text-[var(--sd-ink)]">{item.proposed_by || "—"}</span>
              {item.proposed_on ? ` · ${when(item.proposed_on)}` : ""}
            </p>
          )}
        </CardHeading>
        {value && (
          <div className="w-full shrink-0 sm:w-auto sm:text-right" data-testid="approval-value">
            <p className="text-[10.5px] uppercase tracking-[0.12em] text-[var(--sd-quiet)]">{value.label}</p>
            <p className="text-[18px] font-semibold tabular-nums text-[var(--sd-ink)]">{fmt(value.amount)}</p>
          </div>
        )}
      </div>

      <CardContent className="flex flex-1 flex-col gap-3 pt-0">
        <div className="rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] px-3.5 py-2.5 text-[13px]">
          <p className="text-[10.5px] uppercase tracking-[0.12em] text-[var(--sd-quiet)]">Reason</p>
          <p className="text-[var(--sd-ink)]">{item.reason || "No reason written"}</p>
          {item.evidence && item.evidence !== item.reason && (
            <p className="mt-1 text-[12px] text-[var(--sd-muted)]">Evidence: {item.evidence}</p>
          )}
        </div>

        <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-[12.5px] sm:grid-cols-3">
          <Stat label="Lactation" value={s.lactation_status} />
          <Stat label="Yield" value={s.lactation_avg_yield} />
          <Stat label="Repro status" value={s.repro_status || "—"} />
          <Stat label="Health" value={s.health} />
          <Stat label="Cost / day" value={f.cost_per_day == null ? "n/a" : fmt(f.cost_per_day)} />
          <Stat label="Output / day" value={f.output_per_day == null ? "n/a" : fmt(f.output_per_day)} />
        </dl>

        {claimRecord && item.action !== "approve_cull" && (
          <p className="text-[12.5px]" data-testid="claim-record-line">
            Insurance disposal: the insurer has decided the claim. Nothing is sold, so there is no delivery note; you
            sign the disposal record itself.
          </p>
        )}
        {item.action !== "approve_cull" && !claimRecord && (
          <p className="text-[12.5px] text-[var(--sd-ink)]">
            Buyer {item.buyer_name || "—"} · invoice {item.sales_invoice} ·{" "}
            {item.invoice?.paid ? "paid" : (item.invoice?.status ?? "draft").toLowerCase()}
            {item.delivery_note ? ` · delivery note ${item.delivery_note}` : ""}
          </p>
        )}

        {!!item.links?.length && (
          <ul className="flex flex-wrap gap-1.5" aria-label="Records" data-testid="approval-links">
            {item.links.map((l) => (
              <li key={l.url}>
                <a
                  href={l.url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-[var(--sd-radius-pill)] border border-[var(--sd-line)] px-2.5 py-1 text-[11.5px] text-[var(--sd-ink)] hover:bg-[var(--sd-bg-soft)]"
                >
                  {l.label}
                  <ExternalLink className="h-3 w-3 text-[var(--sd-quiet)]" />
                </a>
              </li>
            ))}
          </ul>
        )}

        <div>
          <button
            type="button"
            onClick={() => setDetails(!details)}
            aria-expanded={details}
            className="inline-flex items-center gap-1 text-[12px] font-medium text-[var(--sd-muted)] hover:text-[var(--sd-ink)]"
          >
            {details ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
            Cost breakdown and trail
          </button>
          {details && (
            <div className="mt-2 flex flex-col gap-3 rounded-[var(--sd-radius-lg)] border border-[var(--sd-line)] px-3.5 py-3 text-[12.5px]">
              <div>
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
                <p className="mt-1 text-[var(--sd-muted)]">Weekly yield {s.weekly_avg_yield}</p>
              </div>
              <CaseTrail steps={item.trail} />
            </div>
          )}
        </div>

        {mayAct && (
          <div className="mt-auto flex flex-col gap-3 border-t border-[var(--sd-line)] pt-3">
            {item.action === "sign_form" && <SignaturePad label="Director / CEO signature" onChange={setSignature} />}
            {rejecting ? (
              <div className="flex flex-col gap-2" data-testid="reject-form">
                <Label htmlFor={`rej-${item.name}`}>Why are you rejecting it?</Label>
                <Textarea
                  id={`rej-${item.name}`}
                  value={reason}
                  autoFocus
                  placeholder="The manager sees this reason on the case."
                  onChange={(e) => setReason(e.target.value)}
                />
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="destructive"
                    disabled={busy || !reason.trim()}
                    onClick={() => run(() => rejectCull(item.name, reason.trim()), "The case is refused.")}
                  >
                    Reject
                  </Button>
                  <Button variant="ghost" disabled={busy} onClick={() => setRejecting(false)}>
                    Cancel
                  </Button>
                </div>
              </div>
            ) : (
              <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
                {item.action === "approve_cull" && (
                  <Button
                    className="sm:min-w-[14rem]"
                    disabled={busy}
                    onClick={() => run(() => ceoApproveCull(item.name), `${s.name} is approved for culling.`)}
                  >
                    <ShieldCheck />
                    Confirm &amp; approve for culling
                  </Button>
                )}
                {item.action === "approve_value" && (
                  <Button
                    className="sm:min-w-[14rem]"
                    disabled={busy}
                    onClick={() => run(() => ceoApproveValue(item.name), "The sale value is approved.")}
                  >
                    <BadgeDollarSign />
                    Approve sale value
                  </Button>
                )}
                {item.action === "sign_form" && (
                  <Button
                    className="sm:min-w-[14rem]"
                    disabled={busy || !signature}
                    onClick={() =>
                      run(() => signDisposalForm(item.name, signature), `${s.name} has left the farm and her herd.`)
                    }
                  >
                    <PenLine />
                    {claimRecord && !item.has_delivery_note ? "Sign disposal record" : "Sign disposal form"}
                  </Button>
                )}
                {item.action !== "sign_form" && (
                  <Button variant="outline" disabled={busy} onClick={() => setRejecting(true)}>
                    Reject…
                  </Button>
                )}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-w-0 flex-col">
      <dt className="text-[10.5px] uppercase tracking-[0.12em] text-[var(--sd-quiet)]">{label}</dt>
      <dd className="break-words text-[var(--sd-ink)]">{value}</dd>
    </div>
  );
}
