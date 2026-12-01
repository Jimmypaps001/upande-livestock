/**
 * The four ways an animal leaves the farm.
 *
 * The flow names, the gate names and the order between them are the server's
 * — serverscripts/common/culling.py owns them, and duplicating that ordering
 * here would let the page offer a button the server then refuses. What this
 * file adds is the reading of a case, not a second opinion about it.
 */
import { call, type Envelope } from "@/lib/frappe";
import type { AnimalSummary } from "@/lib/animals";

const NS = "upande_livestock.serverscripts.culling";
const BOARD = `${NS}.cull_board.cull_board`;
const EVIDENCE = `${NS}.cull_evidence.cull_evidence`;
const RAISE = `${NS}.raise_cull.raise_cull`;
const VERDICT = `${NS}.vet_verdict.vet_verdict`;
const APPROVE = `${NS}.approve_cull.approve_cull`;
const REJECT = `${NS}.reject_cull.reject_cull`;
const POST = `${NS}.post_cull.post_cull`;
const MORTALITY = `${NS}.record_mortality.record_mortality`;
const CANDIDATES = `${NS}.cull_candidates.cull_candidates`;
const DISPOSAL = "upande_livestock.serverscripts.disposal";
const BUYER_SEARCH = `${DISPOSAL}.buyer_search.buyer_search`;
const CREATE_BUYER = `${DISPOSAL}.create_buyer.create_buyer`;
const SALE_TERMS = `${DISPOSAL}.sale_terms.sale_terms`;
const SEND_FOR_CEO = `${NS}.send_for_ceo_approval.send_for_ceo_approval`;
const CEO_APPROVE = `${NS}.ceo_approve_cull.ceo_approve_cull`;
const CEO_VALUE = `${NS}.ceo_approve_value.ceo_approve_value`;
const DELIVERY_NOTE = `${NS}.generate_delivery_note.generate_delivery_note`;
const SIGN_FORM = `${NS}.sign_disposal_form.sign_disposal_form`;
const CEO_APPROVALS = `${NS}.ceo_approvals.ceo_approvals`;
const CULL_TRAIL = `${NS}.cull_trail.cull_trail`;
const RAISE_CLAIM = `${NS}.raise_disposal_claim.raise_disposal_claim`;
const SETTLE_CLAIM = `${NS}.settle_disposal_claim.settle_disposal_claim`;
const CONFIRM_DEATH = `${NS}.confirm_insurer_death.confirm_insurer_death`;
const START_SALVAGE = `${NS}.start_salvage.start_salvage`;
const DISPOSAL_CLAIMS = `${NS}.disposal_claims.disposal_claims`;

export type Flow = "Sale" | "Disposal" | "Mortality" | "Gift" | "Claim";
export type ReviewStatus =
  | "Draft"
  | "Awaiting CEO"
  | "Awaiting Vet"
  | "Awaiting Approval"
  | "Approved"
  | "Awaiting CEO Value"
  | "Awaiting Payment"
  | "Awaiting CEO Signature"
  | "Awaiting Claim"
  | "Insurance Claimed"
  | "Death Confirmed"
  | "Rejected"
  | "Posted";

export const FLOWS: { flow: Flow; label: string; blurb: string }[] = [
  {
    flow: "Sale",
    label: "Sell her",
    blurb: "The CEO approves, a vet passes her fit, then the buyer, the invoice, payment and the CEO's signature.",
  },
  {
    flow: "Disposal",
    label: "Dispose of her",
    blurb: "For a sick animal. The vet's recommendation is the decision.",
  },
  {
    flow: "Mortality",
    label: "Record a death",
    blurb: "Already happened. Nobody approves it — it is recorded and posted at once.",
  },
  {
    flow: "Gift",
    label: "Give her away",
    blurb: "No health question. A manager signs, and the recipient is recorded.",
  },
  {
    flow: "Claim",
    label: "Claim the insurance",
    blurb:
      "For an insured animal. The CEO approves, the vet recommends disposal, then the accountant claims the insurer; if the insurer confirms she died she can be salvaged first.",
  },
];

/** The flows that start as a proposal to the CEO and have the vet after her. */
export const PROPOSED: readonly Flow[] = ["Sale", "Claim"];

/** True when a case is sold like a sale: a Sale, or an insurance case that went on to salvage. */
export const sellsLikeASale = (c: { flow: Flow; salvage?: boolean }) =>
  c.flow === "Sale" || (c.flow === "Claim" && !!c.salvage);

/**
 * The causes a death may be recorded under.
 *
 * A fixed list, and the same one the server holds: "sick" typed forty ways is
 * the reason no farm can say what it loses cows to. Detail goes in the remarks.
 */
export const DEATH_CAUSES = [
  "Disease — mastitis",
  "Disease — East Coast Fever",
  "Disease — other tick-borne",
  "Disease — other",
  "Calving complications",
  "Metabolic (milk fever, ketosis, bloat)",
  "Injury / accident",
  "Predation",
  "Poisoning",
  "Old age",
  "Unknown",
] as const;

export const VERDICTS = ["Fit for sale", "Not fit for sale", "Recommends disposal"] as const;
export type Verdict = (typeof VERDICTS)[number];

export interface CullCase {
  name: string;
  animal: string;
  animal_name: string | null;
  herd: string | null;
  disposal_date: string;
  disposal_type: string;
  flow: Flow;
  status: ReviewStatus;
  waiting_on: string;
  evidence: string | null;
  was_productive: boolean;
  death_cause: string | null;
  vet_verdict: Verdict | null;
  vet_on: string | null;
  sale_price: number;
  /** FARM-TYPE: the latest weighing (beef per-kg sales), when the server sends it. */
  latest_weight_kg?: number | null;
  /** Beef per-kg fields, when the server sends them (the sale itself is priced on price_basis). */
  price_per_kg?: number;
  exit_weight_kg?: number;
  buyer_name: string | null;
  /** The Customer the sale is invoiced to, once the approval has chosen one. */
  customer?: string | null;
  price_basis?: PriceBasis | null;
  weight_kg?: number | null;
  rate?: number | null;
  payment_terms?: string | null;
  mode_of_payment?: string | null;
  /** How to reach them. Written by raise/approve, and read back here so the
   *  approval panel can show what the case already holds. */
  buyer_contact: string | null;
  gift_destination: string | null;
  gifted_to: string | null;
  /** The sale's ERPNext documents, and whether the invoice is paid (read from the Sales Invoice). */
  sales_invoice?: string | null;
  delivery_note?: string | null;
  approved_value?: number | null;
  invoice?: InvoiceState | null;
  trail?: TrailStep[];
  /** Insurance cases: the Upande Asset claim, the sum insured, whether she is being salvaged, and the
   *  amount the claim is (sum insured minus the salvage sale) while it is still to be raised. */
  claim?: string | null;
  claim_info?: ClaimInfo | null;
  salvage?: boolean;
  sum_insured?: number;
  claim_amount?: number;
}

/** An Upande Asset Insurance Claim as the board shows it. */
export interface ClaimInfo {
  name: string;
  status: string;
  docstatus: number;
  loss_treatment: string;
  incident_type: string | null;
  amount_claimed: number | null;
  amount_approved: number | null;
  amount_received: number | null;
  outstanding_amount: number | null;
  insurer: string | null;
  policy_number: string | null;
  missing_documents: string[];
  url: string;
}

export interface InvoiceState {
  invoice: string | null;
  docstatus: number | null;
  status: string | null;
  grand_total: number;
  outstanding: number;
  paid: boolean;
}

/** One thing that happened to a case: who approved or signed it, and when. */
export interface TrailStep {
  label: string;
  by: string | null;
  by_name: string | null;
  on: string;
}

export interface FlaggedAnimal {
  name: string;
  burn_name: string | null;
  herd: string | null;
  reason: string | null;
  marked_on: string | null;
  marked_by: string | null;
}

export interface DepartedAnimal {
  name: string;
  animal: string;
  animal_name: string | null;
  disposal_date: string;
  disposal_type: string;
  flow: Flow | null;
  death_cause: string | null;
  sale_price: number;
  sales_invoice: string | null;
  journal_entry: string | null;
  claim: string | null;
  claim_status: string | null;
  claimed_amount: number | null;
  payout_amount: number | null;
}

export interface FarmAnimal {
  name: string;
  burn_name: string | null;
  sex: "Female" | "Male";
  current_herd: string | null;
  breed: string | null;
  date_of_birth: string | null;
  image: string | null;
  thumb?: string | null;
}

export interface CullBoard {
  animals: FarmAnimal[];
  cases: CullCase[];
  flagged: FlaggedAnimal[];
  recent: DepartedAnimal[];
  counts: {
    claims?: number;
    awaiting_ceo?: number;
    awaiting_payment?: number;
    awaiting_vet: number;
    awaiting_approval: number;
    ready_to_post: number;
    flagged: number;
  };
}

export interface Policy {
  insurer: string | null;
}

export interface Evidence {
  animal: string;
  name: string;
  herd: string | null;
  status: string;
  measures: { key: string; label: string; hers: number | null; herd: number | null; below: boolean; hint: string }[];
  below: number;
  measured: number;
  was_productive: boolean;
  /** The latest weighing, when the server sends it (per-kg sales). */
  latest_weight_kg?: number | null;
  case: string;
  book_value: number;
  is_capitalised: boolean;
  asset: string | null;
  policy: Policy | null;
  /** Upande Asset cover: whether she can take the claim route, and what she is insured for. */
  cover?: { state: string; sumInsured: number | null } | null;
}

export function getCullBoard(): Promise<Envelope<CullBoard>> {
  return call<CullBoard>(BOARD, { payload: {} });
}

export function getCullEvidence(animal: string): Promise<Envelope<Evidence>> {
  return call<Evidence>(EVIDENCE, { animal });
}

export interface RaiseInput {
  animal: string;
  flow: Flow;
  reason?: string;
  disposal_date?: string;
  death_cause?: string;
  gifted_to?: string;
  gift_destination?: string;
  buyer_name?: string;
  buyer_contact?: string;
  sale_price?: number;
  vet?: string;
}

export function raiseCull(input: RaiseInput) {
  return call<{ name: string; status: ReviewStatus; evidence: string; was_productive: boolean; policy: Policy | null }>(
    RAISE,
    { payload: input },
  );
}

export function vetVerdict(caseName: string, verdict: Verdict, notes?: string, vet?: string) {
  return call<{ name: string; status: ReviewStatus; verdict: Verdict }>(VERDICT, {
    payload: { case: caseName, verdict, notes, vet: vet || undefined },
  });
}

export type PriceBasis = "Per head" | "Per kg";

/** What the sale form settles; the server works out the rest and refuses an incomplete sale. */
export interface SaleDraft {
  customer: string;
  price_basis: PriceBasis;
  sale_price: string;
  rate: string;
  weight_kg: string;
  payment_terms: string;
  mode_of_payment: string;
}

export const BLANK_SALE: SaleDraft = {
  customer: "", price_basis: "Per head", sale_price: "", rate: "", weight_kg: "", payment_terms: "", mode_of_payment: "",
};

export interface Buyer {
  name: string;
  customer_name: string;
  customer_type: string;
  tax_id: string | null;
  mobile_no: string | null;
  payment_terms: string | null;
}

export interface BuyerCard extends Buyer {
  email_id: string | null;
  customer_group: string | null;
  territory: string | null;
  default_currency: string | null;
  default_price_list: string | null;
  address: string;
  receivable: string | null;
  disabled: number;
}

export interface SaleLine {
  item_code: string;
  item_name: string;
  asset: string | null;
  qty: number;
  uom: string;
  rate: number;
  amount: number;
  income_account: string;
  cost_center: string;
}

export interface SalePreview {
  customer: BuyerCard | null;
  terms: {
    company: string; currency: string; price_list: string | null; payment_terms: string | null; due_date: string;
    mode_of_payment: string | null; payment_type_code: string; cost_center: string | null; farm: string | null;
    business_unit: string | null; taxes_template: string | null; debit_to: string | null; amount: number;
    price_basis: PriceBasis; rate: number | null; weight_kg: number | null;
  };
  missing: string[];
  notes: string[];
  lines: SaleLine[];
  taxes: { description: string; rate: number; amount: number }[];
  net_total?: number;
  grand_total?: number;
  tax_label?: string;
  weight_kg: number | null;
  options: { payment_terms: string[]; modes_of_payment: string[] };
}

/** The draft's terms as the endpoints take them: numbers as numbers, blanks left out. */
export function saleTerms(d: SaleDraft) {
  const n = (v: string) => (v.trim() && Number.isFinite(Number(v)) ? Number(v) : undefined);
  return {
    customer: d.customer || undefined,
    price_basis: d.price_basis,
    sale_price: d.price_basis === "Per head" ? n(d.sale_price) : undefined,
    rate: d.price_basis === "Per kg" ? n(d.rate) : undefined,
    weight_kg: n(d.weight_kg),
    payment_terms: d.payment_terms || undefined,
    mode_of_payment: d.mode_of_payment || undefined,
  };
}

export function buyerSearch(term: string) {
  return call<{ buyers: Buyer[] }>(BUYER_SEARCH, { payload: { term } });
}

export function createBuyer(input: {
  customer_name: string;
  phone: string;
  tax_id?: string;
  email?: string;
  customer_type?: string;
  payment_terms?: string;
}) {
  return call<{ name: string; existing: boolean }>(CREATE_BUYER, { payload: input });
}

export function getSalePreview(animal: string, d: SaleDraft, postingDate?: string) {
  return call<SalePreview>(SALE_TERMS, { payload: { animal, posting_date: postingDate, ...saleTerms(d) } });
}

export function approveCull(caseName: string, terms: {
    sale_price?: number;
    buyer_name?: string;
    buyer_contact?: string;
    customer?: string;
    price_basis?: PriceBasis;
    rate?: number;
    weight_kg?: number;
    payment_terms?: string;
    mode_of_payment?: string;
  } = {}) {
  return call<{ name: string; status: ReviewStatus; sales_invoice?: string | null } & Mailed>(APPROVE, {
    payload: { case: caseName, ...terms },
  });
}

export function rejectCull(caseName: string, reason: string) {
  return call<{ name: string; status: ReviewStatus }>(REJECT, {
    payload: { case: caseName, reason },
  });
}

export function postCull(caseName: string, operator?: string) {
  return call<{
    name: string;
    animal: string;
    animal_status: string;
    herd_before: string | null;
    herd_now: string | null;
    claim: { name: string; insurer: string; claimed_amount: number } | null;
    /** Withdrawal warnings from the disposal: the exit stood, the farm is told. */
    warnings?: string[];
  }>(POST, { payload: { case: caseName, operator } });
}

export function recordMortality(input: {
  animal: string;
  death_cause: string;
  remarks?: string;
  death_date?: string;
  operator?: string;
  vet?: string;
}) {
  return call<{ name: string; animal: string; claim: { name: string; claimed_amount: number } | null }>(
    MORTALITY,
    { payload: input },
  );
}

/**
 * What a live sale comes to: exit weight x price per kg, to the cent.
 *
 * A preview only — the server computes the amount that is booked. `null` while
 * either figure is missing, so the page shows a prompt instead of a zero.
 * Used by the one-step Exit dialog (components/disposal/ExitDialog).
 */
export function saleAmount(weightKg: number | null | undefined, perKg: number | null | undefined): number | null {
  if (!weightKg || !perKg || weightKg <= 0 || perKg <= 0) return null;
  return Math.round(weightKg * perKg * 100) / 100;
}

/**
 * The one word for what a case is waiting on, for a badge.
 *
 * Derived from the status rather than stored, because the server is the only
 * thing that moves a case and the page must never look ahead of it.
 */
export function toneFor(status: ReviewStatus): "wait" | "ready" | "done" | "stopped" {
  if (status === "Approved" || status === "Awaiting CEO Signature") return "ready";
  if (status === "Posted") return "done";
  if (status === "Rejected") return "stopped";
  return "wait";
}

/**
 * The farm's roster in the shape the animal search speaks.
 *
 * The cycle stage is not carried: working it out needs the breeding history,
 * and on this page it would only tint a dot. Everything here is still on the
 * farm by construction — the board serves only active animals — so they all
 * read as `open` rather than claiming a stage nobody computed.
 */
export function asSummaries(animals: FarmAnimal[]): AnimalSummary[] {
  return animals.map((a) => ({
    id: a.name,
    name: a.burn_name || a.name,
    sex: a.sex,
    herd: a.current_herd || "no herd",
    breed: a.breed,
    bornOn: a.date_of_birth,
    status: "Active",
    stage: "open",
    photo: a.image,
    thumb: a.thumb ?? null,
  }));
}

/** Why one cow is on the suggested list, and what it is worth in the ranking. */
export interface CullReason {
  key: "abortions" | "not_holding" | "open" | "sick" | "interval" | "produce";
  label: string;
  detail: string;
  weight: number;
}

/** Her figure beside the herd's. Higher is worse on every measure here. */
export interface CullBar {
  label: string;
  hers: number;
  herd: number;
  unit: string;
  worse: boolean;
}

export interface CullYear {
  year: number;
  calvings: number;
  abortions: number;
  services: number;
  sick_days: number;
}

export interface CullCandidate {
  animal: string;
  name: string;
  herd: string | null;
  status: string;
  age_days: number | null;
  score: number;
  reasons: CullReason[];
  bars: CullBar[];
  years: CullYear[];
}

export interface CullCandidates {
  candidates: CullCandidate[];
  considered: number;
  flagged_count: number;
  herd: {
    calving_interval: number | null;
    open_days: number | null;
    sick_days: number | null;
  };
  /** False on this farm — Milk Recording is per herd, so "low produce" cannot
   *  mean litres and the screen says so rather than implying otherwise. */
  per_animal_milk: boolean;
}

export const getCullCandidates = (limit?: number) =>
  call<CullCandidates>(CANDIDATES, { payload: { limit } });


// ── the sale route: CEO -> vet -> buyer -> value -> paid -> delivery note -> signature ──
// The order and the statuses are the server's (common/culling.SALE_CHAIN, docs/culling-flow.md).

export const sendForCeoApproval = (cases: string[]) =>
  call<{ sent: string[]; status: ReviewStatus } & Mailed>(SEND_FOR_CEO, { payload: { cases } });

export const ceoApproveCull = (caseName: string, note?: string) =>
  call<{ name: string; status: ReviewStatus }>(CEO_APPROVE, { payload: { case: caseName, note } });

export const ceoApproveValue = (caseName: string) =>
  call<{ name: string; status: ReviewStatus; approved_value: number }>(CEO_VALUE, { payload: { case: caseName } });

export const generateDeliveryNote = (caseName: string, managerSignature: string) =>
  call<{ name: string; status: ReviewStatus; delivery_note: string } & Mailed>(DELIVERY_NOTE, {
    payload: { case: caseName, manager_signature: managerSignature },
  });

export const signDisposalForm = (caseName: string, signature: string, operator?: string) =>
  call<{ name: string; status: ReviewStatus; animal: string }>(SIGN_FORM, {
    payload: { case: caseName, signature, operator },
  });

export interface Finance {
  herd: string | null;
  cost_per_day: number | null;
  output_per_day: number | null;
  net_per_day: number | null;
  milk_kg_30: number | null;
  milk_kg_7: number | null;
  breakdown: { label: string; value: number; unit: string }[];
  basis: string;
}

export interface KeyStats {
  animal: string;
  name: string;
  burn_number: string;
  ear_tag: string;
  photo: string | null;
  herd: string | null;
  breed: string | null;
  age_years: number | null;
  lactation_status: string;
  lactation_avg_yield: string;
  weekly_avg_yield: string;
  repro_status: string | null;
  health: string;
  acquisition_cost: number;
  finance: Finance;
}

export type ApprovalAction = "approve_cull" | "approve_value" | "sign_form";

export interface ApprovalItem {
  name: string;
  animal: string;
  animal_name: string | null;
  status: ReviewStatus;
  action: ApprovalAction;
  reason: string | null;
  evidence: string | null;
  buyer_name: string | null;
  sale_price: number | null;
  sales_invoice: string | null;
  invoice: InvoiceState | null;
  delivery_note: string | null;
  approved_value: number | null;
  /** Insurance cases have no delivery note when nothing is sold: the CEO signs the disposal record. */
  flow?: Flow;
  has_delivery_note?: boolean;
  trail: TrailStep[];
  stats: KeyStats;
  /** Who sent it to the CEO, and when (custom_sent_by / custom_sent_on). */
  proposed_by?: string | null;
  proposed_on?: string | null;
  /** Insurance: the sum insured on the case. */
  sum_insured?: number | null;
  salvage?: boolean;
  claim?: ClaimInfo | null;
  /** The records behind the case that THIS user may open (the server leaves out the rest). */
  links?: { label: string; url: string }[];
}

/** What a step that emails somebody says about the email (common/notify_mail): who got it, and why nobody did. */
export interface Mailed {
  told?: string[];
  emailed?: string[];
  /** Set when the email could not go (no outgoing account, nobody with an email address). */
  mail_warning?: string | null;
}

export const getCeoApprovals = () =>
  call<{ items: ApprovalItem[]; counts: Record<ApprovalAction, number> }>(CEO_APPROVALS, { payload: {} });

export interface CullTrail {
  approved_for_culling: boolean;
  cases: {
    name: string;
    flow: Flow;
    status: ReviewStatus;
    sales_invoice: string | null;
    invoice: InvoiceState | null;
    delivery_note: string | null;
    rejected_reason: string | null;
    trail: TrailStep[];
    /** "Culled – disposed" or "Culled – disposed – salvaged", once an insurance case has posted. */
    outcome?: string | null;
    claim?: ClaimInfo | null;
    salvage?: boolean;
    sum_insured?: number | null;
  }[];
}

export const getCullTrail = (animal: string) => call<CullTrail>(CULL_TRAIL, { payload: { animal } });


// ── the insurance claim routes (common/claims.py, culling.CLAIM_CHAIN) ──
// A: claim the insurer, who decides. B: the insurer confirms she died, then salvage her or claim outright.

export interface ClaimDoc {
  document_name: string;
  attachment?: string;
  remarks?: string;
}

export const raiseDisposalClaim = (caseName: string, input: { incident_type?: string; notes?: string; documents?: ClaimDoc[] } = {}) =>
  call<{ name: string; status: ReviewStatus; claim: string; claim_status: string; treatment: string; amount_claimed: number; missing_documents: string[] }>(
    RAISE_CLAIM, { payload: { case: caseName, ...input } });

export const settleDisposalClaim = (caseName: string, decision: "Approved" | "Rejected", input: { amount_approved?: number; reason?: string } = {}) =>
  call<{ name: string; status: ReviewStatus; claim: string; claim_status: string; amount_approved: number }>(
    SETTLE_CLAIM, { payload: { case: caseName, decision, ...input } });

export const confirmInsurerDeath = (caseName: string, input: { death_cause: string; death_date?: string; remarks?: string }) =>
  call<{ name: string; status: ReviewStatus; death_cause: string }>(CONFIRM_DEATH, { payload: { case: caseName, ...input } });

export const startSalvage = (caseName: string) =>
  call<{ name: string; status: ReviewStatus }>(START_SALVAGE, { payload: { case: caseName } });

export interface ClaimRow {
  case: string;
  animal: string;
  animal_name: string | null;
  disposal_date: string;
  status: ReviewStatus;
  salvage: boolean;
  sum_insured: number;
  docstatus: number;
  claim: string;
  claim_status: string | null;
  loss_treatment: string | null;
  amount_claimed: number;
  amount_approved: number;
  amount_received: number;
  outstanding_amount: number;
  missing_documents: string[];
}

export const getDisposalClaims = (status?: string) =>
  call<{ claims: ClaimRow[]; incident_types: string[]; default_incident_type: string | null }>(DISPOSAL_CLAIMS, {
    payload: { status },
  });
