import { useCallback, useEffect, useMemo, useState } from "react";
import { Flag, Search, Stethoscope } from "lucide-react";
import { CaseBadge } from "@/components/culling/CaseBadge";
import { ClaimSteps } from "@/components/culling/ClaimSteps";
import { ClaimsList } from "@/components/culling/ClaimsList";
import { CullSuggestions } from "@/components/culling/CullSuggestions";
import { RaiseCase } from "@/components/culling/RaiseCase";
import { Figure, FigureRow } from "@/components/Figure";
import { Notice } from "@/components/feeding/Notice";
import { Page, PageHeading } from "@/components/PageShell";
import { RefreshButton } from "@/components/RefreshButton";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeaderRow,
  CardHeading,
  CardTitle,
  CardTools,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { RowsSkeleton } from "@/components/Loading";
import { can } from "@/lib/can";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useToast } from "@/components/Toast";
import { isError } from "@/lib/frappe";
import { SaleTerms } from "@/components/culling/SaleTerms";
import { CaseTrail } from "@/components/culling/CaseTrail";
import { SignaturePad } from "@/components/culling/SignaturePad";
import {
  approveCull,
  asSummaries,
  BLANK_SALE,
  saleTerms,
  type SaleDraft,
  getCullBoard,
  generateDeliveryNote,
  postCull,
  PROPOSED,
  rejectCull,
  sellsLikeASale,
  sendForCeoApproval,
  settleClaim,
  vetVerdict,
  VERDICTS,
  type CullBoard,
  type CullCase,
  type Verdict,
} from "@/lib/culling";
import { OperatorField } from "@/components/events/OperatorField";
import { VetField } from "@/components/events/VetField";
import { useOperator } from "@/lib/operator";
import { useVetChoice } from "@/lib/vets";
import { cn, fmt, todayISO} from "@/lib/utils";

/**
 * Everything leaving the farm, and whose turn each case is.
 *
 * ONE QUEUE, NOT FOUR SCREENS. The four flows differ in who signs and what
 * posts, but they are one job — a person opening this page wants to know what
 * is waiting on them, not which of four kinds of departure it happens to be.
 * Written as four pages, the gate that matters is always on the page nobody
 * opened.
 *
 * The case, once opened, is never recomputed. It is the argument that was made
 * on the day against the herd as it stood; a cow raised when she was bottom of
 * the herd should not quietly stop being a candidate because two worse ones
 * were bought in since.
 */
export function Culling() {
  const [board, setBoard] = useState<CullBoard | null>(null);
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // When each open claim was paid, keyed by claim. Defaults to today per row.
  const [paidOn, setPaidOn] = useState<Record<string, string>>({});
  const [tab, setTab] = useState("queue");
  // Opening a case is whoever may create one; the other tabs only read.
  const mayRaise = can.create("Livestock Disposal");
  const [preselect, setPreselect] = useState<string | null>(null);
  const [term, setTerm] = useState("");
  const toast = useToast();
  const [notes, setNotes] = useState("");
  // The sale's terms (buyer, price, payment terms) and whether the invoice they
  // make would save; the Approve button waits on the second.
  const [sale, setSale] = useState<SaleDraft>(BLANK_SALE);
  const who = useOperator();

  const load = useCallback(async () => {
    setLoading(true);
    const r = await getCullBoard();
    setLoading(false);
    if (isError(r)) {
      setFailure(r.error);
      return;
    }
    setFailure(null);
    setBoard(r);
    setActive((current) =>
      current && r.cases.some((c) => c.name === current) ? current : r.cases[0]?.name ?? null,
    );
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const all = board?.cases ?? [];
  // A QUEUE YOU SCROLL PAST IS A QUEUE NOBODY READS. Every open case on one
  // unbroken list meant the gate waiting on you was somewhere below the fold,
  // under thirty that are not; the list is filtered and its own scroller now,
  // so the page itself never grows past a screen.
  const cases = useMemo(() => {
    const q = term.trim().toLowerCase();
    if (!q) return all;
    return all.filter((c) =>
      [c.animal_name || c.animal, c.flow, c.status, c.herd || "", c.waiting_on || ""]
        .some((f) => String(f).toLowerCase().includes(q)),
    );
  }, [all, term]);
  const roster = useMemo(() => asSummaries(board?.animals ?? []), [board?.animals]);
  // Off the full list, not the filtered one: typing in the search box must not
  // blank the case a person is part way through deciding.
  const chosen = useMemo(() => all.find((c) => c.name === active) ?? null, [all, active]);

  useEffect(() => {
    setNotes("");
    setSale({
      ...BLANK_SALE,
      customer: chosen?.customer ?? "",
      sale_price: chosen?.sale_price ? String(chosen.sale_price) : "",
      price_basis: chosen?.price_basis ?? "Per head",
      rate: chosen?.rate ? String(chosen.rate) : "",
      weight_kg: chosen?.weight_kg ? String(chosen.weight_kg) : "",
      payment_terms: chosen?.payment_terms ?? "",
      mode_of_payment: chosen?.mode_of_payment ?? "",
    });
  }, [chosen?.name]);

  async function act(fn: () => Promise<{ error?: string } | Record<string, unknown>>, said: string) {
    setBusy(true);
    const r = (await fn()) as { error?: string };
    setBusy(false);
    if (isError(r)) {
      toast(r.error, "error");
      return;
    }
    toast(said);
    void load();
  }

  return (
    <Page>
      <PageHeading eyebrow="Upande Livestock · Herd" title="Culling">
        Every animal leaving the farm passes through here — sold, disposed of,
        died or given away. Her records stay; only her place in a herd, in the
        head count and in the feed run goes.
      </PageHeading>

      {failure && <Notice tone="error">{failure}</Notice>}

      <FigureRow>
        <Figure loading={!board} label="With the CEO" value={String(board?.counts.awaiting_ceo ?? 0)} hint="approval, value or signature" />
        <Figure loading={!board} label="With the vet" value={String(board?.counts.awaiting_vet ?? 0)} hint="awaiting a health verdict" />
        <Figure loading={!board} label="With the manager" value={String(board?.counts.awaiting_approval ?? 0)} hint="awaiting a signature" />
        <Figure loading={!board} label="Ready to post" value={String(board?.counts.ready_to_post ?? 0)} hint="approved, not yet gone" />
        <Figure loading={!board} label="Insurance claims" value={String(board?.counts.claims ?? 0)} hint="with the accountant or the insurer" />
        <Figure loading={!board} label="Flagged" value={String(board?.counts.flagged ?? 0)} hint="marked for review, no case yet" />
      </FigureRow>

      {/* FOUR JOBS, FOUR TABS. One column held the queue, the suggestions, the
          raise form and everything that had already left, so opening a case
          meant scrolling past every case already open — and the four ways an
          animal leaves, which is the decision the page exists for, were the
          part furthest down. */}
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="queue">
            Queue{all.length ? ` (${all.length})` : ""}
          </TabsTrigger>
          {mayRaise && <TabsTrigger value="suggested">Worth a look</TabsTrigger>}
          {mayRaise && <TabsTrigger value="raise">Open a case</TabsTrigger>}
          <TabsTrigger value="claims">Claims</TabsTrigger>
          <TabsTrigger value="gone">Left the farm</TabsTrigger>
        </TabsList>

        <TabsContent value="queue" className="pt-5">
          <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)]">
            <Card className="lg:sticky lg:top-6 lg:self-start">
              <CardHeaderRow>
                <CardHeading>
                  <CardTitle>Open cases</CardTitle>
                  <CardDescription>Whose turn it is, newest first.</CardDescription>
                </CardHeading>
                <CardTools>
                  <RefreshButton onClick={load} loading={loading} label="the queue" />
                </CardTools>
              </CardHeaderRow>
              <CardContent className="flex flex-col gap-3 pt-0">
                {all.length > 6 && (
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--sd-quiet)]" />
                    <Input
                      value={term}
                      onChange={(e) => setTerm(e.target.value)}
                      placeholder="Animal, flow, or who it is with"
                      aria-label="Filter the queue"
                      className="pl-8"
                    />
                  </div>
                )}

                {!board ? (
                  <RowsSkeleton rows={4} />
                ) : !all.length ? (
                  <p className="text-[13px] text-[var(--sd-muted)]">
                    Nothing open. Every animal on the farm is staying on it.
                  </p>
                ) : !cases.length ? (
                  <p className="text-[13px] text-[var(--sd-muted)]">
                    No case matches that.
                  </p>
                ) : (
                  <ul className="flex max-h-[min(58vh,480px)] flex-col gap-1.5 overflow-y-auto pr-1">
                    {cases.map((c) => (
                      <li key={c.name}>
                        <button
                          type="button"
                          onClick={() => setActive(c.name)}
                          className={cn(
                            "flex w-full items-start gap-3 rounded-[var(--sd-radius-lg)] px-3 py-2.5 text-left transition-all",
                            c.name === active ? "bg-[var(--sd-bg-soft)]" : "hover:bg-[var(--sd-bg-soft)]",
                          )}
                        >
                          <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                            <span className="truncate text-[13px] font-medium text-[var(--sd-ink)]">
                              {c.animal_name || c.animal}
                            </span>
                            <span className="text-[11.5px] text-[var(--sd-muted)]">
                              {c.flow} · {c.herd || "no herd"} · {c.disposal_date}
                            </span>
                          </span>
                          <CaseBadge status={c.status} waitingOn={c.waiting_on} />
                        </button>
                      </li>
                    ))}
                  </ul>
                )}

                {!!board?.flagged.length && (
                  <div className="border-t border-[var(--sd-line)] pt-4">
                    <p className="mb-2 flex items-center gap-2 text-[11px] font-medium uppercase tracking-[0.14em] text-[var(--sd-quiet)]">
                      <Flag className="h-3.5 w-3.5" strokeWidth={2} />
                      Marked for review
                    </p>
                    <ul className="flex max-h-[180px] flex-col gap-2 overflow-y-auto">
                      {board.flagged.map((f) => (
                        <li key={f.name} className="px-3 text-[12px] leading-snug text-[var(--sd-muted)]">
                          <span className="font-medium text-[var(--sd-ink)]">{f.burn_name || f.name}</span>
                          {f.reason ? ` — ${f.reason}` : ""}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeaderRow>
                <CardHeading>
                  <CardTitle>{chosen ? chosen.animal_name || chosen.animal : "Nothing selected"}</CardTitle>
                  <CardDescription>
                    {chosen
                      ? `${chosen.flow} · opened ${chosen.disposal_date} · with ${chosen.waiting_on}`
                      : "Pick a case on the left, or open a new one under Open a case."}
                  </CardDescription>
                </CardHeading>
              </CardHeaderRow>
              <CardContent className="flex flex-col gap-4 pt-0">
                {!chosen ? (
                  <p className="text-[13px] text-[var(--sd-muted)]">
                    A case records the argument for letting an animal go, and carries it
                    past the people who have to agree.
                  </p>
                ) : (
                  <CaseChain
                    c={chosen}
                    busy={busy}
                    notes={notes}
                    setNotes={setNotes}
                    sale={sale}
                    setSale={setSale}
                    act={act}
                    who={who}
                  />
                )}
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        {mayRaise && <TabsContent value="suggested" className="pt-5">
          <CullSuggestions
            onPick={(animal) => {
              setPreselect(animal);
              setTab("raise");
            }}
          />
        </TabsContent>}

        {mayRaise && <TabsContent value="raise" className="flex flex-col gap-5 pt-5">
          <Card>
            <CardHeaderRow>
              <CardHeading>
                <CardTitle>Open a case</CardTitle>
                <CardDescription>
                  Any animal on the farm, by any of the four routes. Her figures are
                  shown before the route is chosen.
                </CardDescription>
              </CardHeading>
            </CardHeaderRow>
            <CardContent className="pt-0">
              <RaiseCase
                who={who}
                animals={roster}
                preselect={preselect}
                onRaised={(m) => {
                  toast(m);
                  setPreselect(null);
                  setTab("queue");
                  void load();
                }}
              />
            </CardContent>
          </Card>

          {!!board?.open_claims.length && (
            <Card>
              <CardHeaderRow>
                <CardHeading>
                  <CardTitle>Insurance claims</CardTitle>
                  <CardDescription>
                    Raised and not yet settled. A drafted claim nobody sends is worth nothing.
                  </CardDescription>
                </CardHeading>
              </CardHeaderRow>
              <CardContent className="flex flex-col gap-2 pt-0">
                {board.open_claims.map((cl) => (
                  <div
                    key={cl.name}
                    className="flex flex-wrap items-center gap-3 rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] px-3.5 py-3 shadow-[var(--sd-shadow-inset)]"
                  >
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate text-[13px] font-medium text-[var(--sd-ink)]">
                        {cl.animal} · {fmt(cl.claimed_amount)}
                      </span>
                      <span className="text-[11.5px] text-[var(--sd-muted)]">
                        {cl.policy} · {cl.cause || "no cause given"} · {cl.status}
                      </span>
                    </span>
                    {cl.status === "Draft" && can.write("Livestock Insurance Claim") && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() =>
                          act(() => settleClaim(cl.name, "Submitted"), `${cl.name} is with the insurer.`)
                        }
                      >
                        Sent to the insurer
                      </Button>
                    )}
                    {cl.status === "Submitted" && can.write("Livestock Insurance Claim") && (
                      <div className="flex items-end gap-2">
                        {/* WHEN the insurer paid. The claim has always had a
                            "Paid On" field and nothing ever sent one, so the
                            server booked every settlement as today — a cheque
                            banked last week was dated wrong. Defaults to today,
                            which is right most of the time and wrong silently
                            the rest of it. */}
                        <div className="flex flex-col gap-1.5">
                          <Label htmlFor={`paid-on-${cl.name}`} className="text-[11.5px]">
                            Paid on
                          </Label>
                          <Input
                            id={`paid-on-${cl.name}`}
                            type="date"
                            className="h-8 w-[9.5rem] text-[12.5px]"
                            value={paidOn[cl.name] ?? todayISO()}
                            onChange={(e) =>
                              setPaidOn((p) => ({ ...p, [cl.name]: e.target.value }))
                            }
                          />
                        </div>
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={busy}
                          onClick={() =>
                            act(
                              () =>
                                settleClaim(
                                  cl.name,
                                  "Paid",
                                  cl.claimed_amount,
                                  undefined,
                                  paidOn[cl.name] ?? todayISO(),
                                ),
                              `${cl.name} is settled in full.`,
                            )
                          }
                        >
                          Paid in full
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
        </TabsContent>}

        <TabsContent value="claims" className="pt-5">
          <ClaimsList />
        </TabsContent>

        <TabsContent value="gone" className="pt-5">
          <Card>
            <CardHeaderRow>
              <CardHeading>
                <CardTitle>Recently left</CardTitle>
                <CardDescription>What the farm has to show for it.</CardDescription>
              </CardHeading>
            </CardHeaderRow>
            <CardContent className="pt-0">
              {!board?.recent.length ? (
                <p className="text-[13px] text-[var(--sd-muted)]">
                  Nothing has left the farm through here yet.
                </p>
              ) : (
                <ul className="flex max-h-[min(60vh,560px)] flex-col gap-1 overflow-y-auto">
                  {board.recent.map((r) => (
                    <li
                      key={r.name}
                      className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 px-1 py-1.5 text-[12.5px]"
                    >
                      <span className="text-[var(--sd-ink)]">
                        {r.animal_name || r.animal}
                        <span className="ml-2 text-[var(--sd-muted)]">{r.disposal_type}</span>
                      </span>
                      <span className="tabular-nums text-[var(--sd-quiet)]">
                        {r.disposal_date}
                        {r.sale_price ? ` · ${fmt(r.sale_price)}` : ""}
                        {r.claim ? ` · claim ${r.claim_status?.toLowerCase()}` : ""}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </Page>
  );
}

/**
 * The buttons a case's own position allows, and only those.
 *
 * Which gate a case sits at decides what can be done to it, so the chain is
 * read off `status` rather than off the flow: a sale awaiting a vet and a gift
 * awaiting a manager are the same shape of decision to the person in front of
 * it, and offering an action the server will refuse is worse than offering
 * none.
 */
/** What approving a sale sends: the draft, as numbers, blanks dropped. */
function approvalTerms(d: SaleDraft) {
  const t = saleTerms(d);
  return {
    customer: t.customer,
    price_basis: t.price_basis,
    sale_price: t.sale_price,
    rate: t.rate,
    weight_kg: t.weight_kg,
    payment_terms: t.payment_terms,
    mode_of_payment: t.mode_of_payment,
  };
}

function CaseChain({
  c,
  busy,
  notes,
  setNotes,
  sale,
  setSale,
  act,
  who,
}: {
  c: CullCase;
  busy: boolean;
  notes: string;
  setNotes: (v: string) => void;
  sale: SaleDraft;
  setSale: (v: SaleDraft) => void;
  act: (fn: () => Promise<{ error?: string } | Record<string, unknown>>, said: string) => void;
  who: ReturnType<typeof useOperator>;
}) {
  const { vets, vet, setVet } = useVetChoice();
  const [saleReady, setSaleReady] = useState(false);
  const verdicts: readonly Verdict[] =
    c.flow === "Sale"
      ? (["Fit for sale", "Not fit for sale"] as const)
      : c.flow === "Claim"
        ? (["Recommends disposal"] as const)
        : VERDICTS;
  const sells = sellsLikeASale(c);

  return (
    <>
      {c.evidence && (
        <div className="rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] px-4 py-3.5 text-[13px] leading-relaxed text-[var(--sd-ink)] shadow-[var(--sd-shadow-inset)]">
          {c.evidence}
          {c.was_productive && (
            <p className="mt-2 text-[11.5px] text-[var(--sd-sev-moderate)]">
              She was performing when this case was opened. That is not a refusal — it is
              on the record.
            </p>
          )}
        </div>
      )}

      {c.death_cause && (
        <p className="text-[13px] text-[var(--sd-muted)]">Cause of death: {c.death_cause}</p>
      )}

      {c.vet_verdict && (
        <p className="flex items-center gap-2 text-[13px] text-[var(--sd-muted)]">
          <Stethoscope className="h-4 w-4 shrink-0 text-[var(--sd-quiet)]" strokeWidth={1.75} />
          The vet saw her on {c.vet_on}: {c.vet_verdict.toLowerCase()}.
        </p>
      )}

      {c.status === "Draft" && PROPOSED.includes(c.flow) && can.flag("cull_manager") && (
        <div className="flex flex-col gap-3">
          <Notice tone="info">
            Raised, not yet sent. The CEO approves the animal first, then the vet sees her, then{" "}
            {c.flow === "Claim" ? "the accountant claims the insurer" : "the buyer is found"}. Sending emails the CEO a
            culling proposal with her key stats.
          </Notice>
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={busy}
              onClick={() => act(() => sendForCeoApproval([c.name]), "Sent to the CEO for approval.")}
            >
              Send for approval
            </Button>
            <Button
              variant="outline"
              disabled={busy || !notes.trim()}
              onClick={() => act(() => rejectCull(c.name, notes), "The case is refused.")}
            >
              Refuse
            </Button>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="dr-reason">Reason, if refusing</Label>
            <Textarea id="dr-reason" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
        </div>
      )}

      {c.status === "Awaiting CEO" && (
        <Notice tone="info">With the CEO, who approves it on the Approvals page. The vet is asked after that.</Notice>
      )}

      {c.status === "Awaiting CEO Value" && (
        <Notice tone="info">
          Draft invoice {c.sales_invoice} is made for {fmt(c.invoice?.grand_total ?? c.sale_price)}. It is with the
          CEO to approve the sale value; Accounts cannot submit it before that.
        </Notice>
      )}

      {c.status === "Awaiting Payment" && (
        <PaymentStep c={c} busy={busy} act={act} />
      )}

      {c.status === "Awaiting CEO Signature" && (c.flow !== "Claim" || c.salvage) && (
        <Notice tone="info">
          Paid. Delivery note {c.delivery_note} carries the disposal form; it is with the CEO to sign. Accounts and
          security fill their parts on the delivery note.
        </Notice>
      )}

      {c.status === "Awaiting CEO Signature" && c.flow === "Claim" && !c.salvage && (
        <Notice tone="info">
          The insurer approved claim {c.claim} and her asset is scrapped. Nothing is sold, so there is no delivery note:
          it is with the CEO to sign the disposal record.
        </Notice>
      )}

      <ClaimSteps c={c} busy={busy} act={act} />

      <CaseTrail steps={c.trail} />

      {c.status === "Awaiting Vet" && can.flag("cull_vet") && can.write("Livestock Disposal") && (
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="vet-notes">What the vet found</Label>
            <Textarea id="vet-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
          <VetField vets={vets} value={vet} onChange={setVet} label="Vet who saw her" />
          <div className="flex flex-wrap gap-2">
            {verdicts.map((v) => (
              <Button
                key={v}
                variant={v === "Not fit for sale" ? "outline" : "default"}
                disabled={busy}
                onClick={() =>
                  act(
                    () => vetVerdict(c.name, v, notes, vet),
                    v === "Not fit for sale"
                      ? "The case is closed — she is not fit to sell."
                      : "Recorded. The case has moved on.",
                  )
                }
              >
                {v}
              </Button>
            ))}
          </div>
        </div>
      )}

      {c.status === "Awaiting Approval" && can.write("Livestock Disposal") && (
        <div className="flex flex-col gap-3">
          {sells && can.flag("cull_manager") && (
            <div className="flex flex-col gap-3">
              <SaleTerms
                animal={c.animal}
                postingDate={c.disposal_date}
                draft={sale}
                onDraft={setSale}
                onReady={setSaleReady}
              />
              <p className="text-[11.5px] text-[var(--sd-muted)]">
                The approval is of these terms, not of the idea — so they are settled here
                rather than at posting.
              </p>
            </div>
          )}
          <div className="flex flex-wrap gap-2">
            {can.flag("cull_manager") && <Button
              disabled={busy || (sells && !saleReady)}
              onClick={() =>
                act(
                  () =>
                    approveCull(
                      c.name,
                      sells
                        ? approvalTerms(sale)
                        : {},
                    ),
                  sells
                    ? "The draft invoice is made and is with the CEO for the sale value."
                    : "Approved. She can be posted out.",
                )
              }
            >
              {sells ? "Agree buyer and make the invoice" : "Approve"}
            </Button>}
            <Button
              variant="outline"
              disabled={busy || !notes.trim()}
              onClick={() => act(() => rejectCull(c.name, notes), "The case is refused.")}
            >
              Refuse
            </Button>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="ap-reason">Reason, if refusing</Label>
            <Textarea id="ap-reason" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
        </div>
      )}

      {c.status === "Approved" && can.create("Livestock Disposal") && (c.flow === "Mortality" || can.flag("cull_manager")) && (
        <div className="flex flex-col gap-3">
          <Notice tone="info">
            Posting is the step that cannot be undone by editing a record. She leaves her
            herd, her status becomes final, and the asset is sold or written off.
          </Notice>
          {who.mustAsk && <OperatorField operator={who.operator} onChange={who.setOperator} />}
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={busy || who.needed}
              onClick={() =>
                act(() => postCull(c.name, who.value),
                    `${c.animal} has left the farm and her herd.`)
              }
            >
              Post it
            </Button>
            <Button
              variant="outline"
              disabled={busy || !notes.trim()}
              onClick={() => act(() => rejectCull(c.name, notes), "The case is refused.")}
            >
              Refuse
            </Button>
          </div>
        </div>
      )}
    </>
  );
}


/**
 * Awaiting payment: the invoice's own status says what is next. Accounts submits the draft
 * and records the payment in ERPNext (a Payment Entry); once it reads Paid the manager signs
 * the disposal form here and the delivery note is made.
 */
function PaymentStep({
  c,
  busy,
  act,
}: {
  c: CullCase;
  busy: boolean;
  act: (fn: () => Promise<{ error?: string } | Record<string, unknown>>, said: string) => void;
}) {
  const [signature, setSignature] = useState("");
  const inv = c.invoice;
  const paid = !!inv?.paid;
  return (
    <div className="flex flex-col gap-3">
      <Notice tone="info">
        Invoice {c.sales_invoice}: {paid ? "paid" : inv?.docstatus === 1 ? `unpaid, ${fmt(inv.outstanding)} outstanding` : "draft, waiting for Accounts to submit it"}.
        {paid ? "" : " A delivery note is made once it is paid."}
      </Notice>
      {paid && can.flag("cull_manager") && (
        <>
          <SignaturePad label="Manager's signature" onChange={setSignature} />
          <div>
            <Button
              disabled={busy || !signature}
              onClick={() =>
                act(() => generateDeliveryNote(c.name, signature), "Delivery note made and sent to the CEO to sign.")
              }
            >
              Make the delivery note
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
