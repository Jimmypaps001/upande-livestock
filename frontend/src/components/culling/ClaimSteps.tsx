import { useEffect, useState } from "react";
import { Notice } from "@/components/feeding/Notice";
import { EventDate } from "@/components/EventDate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Picker } from "@/components/ui/picker";
import { Textarea } from "@/components/ui/textarea";
import { can } from "@/lib/can";
import {
  confirmInsurerDeath,
  DEATH_CAUSES,
  getDisposalClaims,
  raiseDisposalClaim,
  settleDisposalClaim,
  startSalvage,
  type CullCase,
} from "@/lib/culling";
import { isError } from "@/lib/frappe";
import { fmt, todayISO } from "@/lib/utils";

type Act = (fn: () => Promise<{ error?: string } | Record<string, unknown>>, said: string) => void;

/**
 * The insurance claim routes of a Claim case, each step only for the role that can take it.
 *
 * The order is the server's (common/culling.CLAIM_CHAIN); this file only draws where a case stands:
 *   after the vet:        the accountant claims the insurer (A) or records that the insurer confirmed she died (B)
 *   death confirmed:      the manager salvages her, or the accountant claims with no salvage
 *   insurance claimed:    the accountant records the insurer's decision
 *   salvage, value fixed: the accountant raises the claim for the sum insured less the salvage sale
 */
export function ClaimSteps({ c, busy, act }: { c: CullCase; busy: boolean; act: Act }) {
  if (c.flow !== "Claim") return null;
  const mayClaim = can.flag("cull_claim");
  const mayManage = can.flag("cull_manager");

  if (c.status === "Awaiting Claim") {
    return mayClaim ? (
      <ClaimFork c={c} busy={busy} act={act} />
    ) : (
      <Notice tone="info">
        The vet has recommended disposal. It is with the accountant, who claims the insurer
        {c.sum_insured ? ` (insured for ${fmt(c.sum_insured)})` : ""} or records that the insurer confirmed she died.
      </Notice>
    );
  }
  if (c.status === "Death Confirmed") {
    return (
      <div className="flex flex-col gap-3" data-testid="death-confirmed">
        <Notice tone="info">
          The insurer confirmed she died{c.death_cause ? ` (${c.death_cause.toLowerCase()})` : ""}. She can be sold for
          salvage first; the claim is then the sum insured ({fmt(c.sum_insured ?? 0)}) less what she fetches. Without
          salvage the claim is the whole sum insured.
        </Notice>
        <div className="flex flex-wrap gap-2">
          {mayManage && (
            <Button disabled={busy} onClick={() => act(() => startSalvage(c.name), "Salvage started. Find the buyer next.")}>
              Salvage her
            </Button>
          )}
          {mayClaim && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => act(() => raiseDisposalClaim(c.name), "Claimed for the sum insured, with no salvage.")}
            >
              Claim without salvage
            </Button>
          )}
        </div>
      </div>
    );
  }
  if (c.status === "Insurance Claimed") return <Claimed c={c} busy={busy} act={act} mayClaim={mayClaim} />;
  if (c.salvage) return <SalvageClaim c={c} busy={busy} act={act} mayClaim={mayClaim} />;
  return null;
}

/** Route A or B: the accountant's two ways out of "Awaiting Claim". */
function ClaimFork({ c, busy, act }: { c: CullCase; busy: boolean; act: Act }) {
  const [types, setTypes] = useState<string[]>([]);
  const [type, setType] = useState("");
  const [notes, setNotes] = useState("");
  const [cause, setCause] = useState<string>(DEATH_CAUSES[0]);
  const [when, setWhen] = useState(todayISO());
  const [remarks, setRemarks] = useState("");
  const [route, setRoute] = useState<"claim" | "death">("claim");

  useEffect(() => {
    let live = true;
    void getDisposalClaims().then((r) => {
      if (!live || isError(r)) return;
      setTypes(r.incident_types ?? []);
      setType((t) => t || r.default_incident_type || r.incident_types?.[0] || "");
    });
    return () => {
      live = false;
    };
  }, []);

  return (
    <div className="flex flex-col gap-3" data-testid="claim-fork">
      <Notice tone="info">
        Insured for {fmt(c.sum_insured ?? 0)}. Claim the insurer, who decides; or, if the insurer says she died,
        record the death and she can be salvaged first.
      </Notice>
      <div className="flex gap-2">
        <Button variant={route === "claim" ? "default" : "outline"} size="sm" onClick={() => setRoute("claim")}>
          Claim the insurer
        </Button>
        <Button variant={route === "death" ? "default" : "outline"} size="sm" onClick={() => setRoute("death")}>
          Insurer confirms she died
        </Button>
      </div>
      {route === "claim" ? (
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="cl-type">Incident type</Label>
            <Picker id="cl-type" value={type} onChange={setType} options={types} label="Incident type" />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="cl-notes">What to tell the insurer</Label>
            <Textarea id="cl-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
          <p className="text-[11.5px] text-[var(--sd-muted)]">
            A Total Loss claim for the sum insured, {fmt(c.sum_insured ?? 0)}. Her asset is scrapped when the insurer approves it.
          </p>
          <div>
            <Button
              disabled={busy || !type}
              onClick={() =>
                act(
                  () => raiseDisposalClaim(c.name, { incident_type: type || undefined, notes: notes || undefined }),
                  "The claim is raised. The insurer's decision is next.",
                )
              }
            >
              Raise the claim
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="cl-cause">Cause of death</Label>
              <Picker id="cl-cause" value={cause} onChange={setCause} options={[...DEATH_CAUSES]} label="Cause of death" />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="cl-when">Date of death</Label>
              <EventDate id="cl-when" value={when} onChange={setWhen} />
            </div>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="cl-remarks">Remarks</Label>
            <Textarea id="cl-remarks" value={remarks} onChange={(e) => setRemarks(e.target.value)} />
          </div>
          <div>
            <Button
              disabled={busy}
              onClick={() =>
                act(
                  () => confirmInsurerDeath(c.name, { death_cause: cause, death_date: when, remarks: remarks || undefined }),
                  "The death is recorded. She can be salvaged, or claimed for outright.",
                )
              }
            >
              Record the death
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

/** The claim is with the insurer: its figures, the papers still to attach, and the decision. */
function Claimed({ c, busy, act, mayClaim }: { c: CullCase; busy: boolean; act: Act; mayClaim: boolean }) {
  const cl = c.claim_info;
  const [approved, setApproved] = useState("");
  const [reason, setReason] = useState("");
  return (
    <div className="flex flex-col gap-3" data-testid="claimed">
      <Notice tone="info">
        Claim {c.claim} {cl ? `(${cl.loss_treatment}, ${cl.status.toLowerCase()}) for ${fmt(cl.amount_claimed ?? 0)}` : ""} is with
        the insurer. When it approves, her asset is scrapped and the CEO signs the disposal record.
        {cl && cl.missing_documents.length > 0 ? ` Papers still to attach: ${cl.missing_documents.join(", ")}.` : ""}
      </Notice>
      {cl && (
        <a className="text-[12px] underline" href={cl.url}>
          Open the claim in Upande Asset
        </a>
      )}
      {mayClaim && (
        <div className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="cl-approved">Amount the insurer approved</Label>
            <Input
              id="cl-approved"
              inputMode="decimal"
              placeholder={cl?.amount_claimed ? String(cl.amount_claimed) : ""}
              value={approved}
              onChange={(e) => setApproved(e.target.value)}
            />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={busy}
              onClick={() =>
                act(
                  () => settleDisposalClaim(c.name, "Approved", { amount_approved: approved ? Number(approved) : undefined }),
                  "The insurer approved. The CEO is asked to sign the disposal record.",
                )
              }
            >
              Insurer approved
            </Button>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="cl-rejected">Why the insurer rejected it</Label>
            <Textarea id="cl-rejected" value={reason} onChange={(e) => setReason(e.target.value)} />
          </div>
          <div>
            <Button
              variant="outline"
              disabled={busy || !reason.trim()}
              onClick={() => act(() => settleDisposalClaim(c.name, "Rejected", { reason }), "Recorded. The case is closed.")}
            >
              Insurer rejected
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

/** Salvage: the claim is the sum insured less the sale, raised once the CEO has fixed the sale value. */
function SalvageClaim({ c, busy, act, mayClaim }: { c: CullCase; busy: boolean; act: Act; mayClaim: boolean }) {
  const valueFixed = ["Awaiting Payment", "Awaiting CEO Signature"].includes(c.status);
  if (!valueFixed && !c.claim) return null;
  return (
    <div className="flex flex-col gap-3" data-testid="salvage-claim">
      {c.claim ? (
        <Notice tone="info">
          Claim {c.claim}
          {c.claim_info ? ` (${c.claim_info.loss_treatment}, ${c.claim_info.status.toLowerCase()}) for ${fmt(c.claim_info.amount_claimed ?? 0)}` : ""}:
          the sum insured less the salvage sale.
        </Notice>
      ) : (
        <>
          <Notice tone="info">
            The claim is the sum insured, {fmt(c.sum_insured ?? 0)}, less the salvage sale, {fmt(c.approved_value ?? 0)}:{" "}
            {fmt(c.claim_amount ?? 0)} (an Impairment claim, which Upande Asset lets sit beside a sale). The CEO cannot
            sign until it is raised.
          </Notice>
          {mayClaim && (
            <div>
              <Button
                disabled={busy}
                onClick={() => act(() => raiseDisposalClaim(c.name), "The claim for the shortfall is raised.")}
              >
                Raise the claim ({fmt(c.claim_amount ?? 0)})
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
