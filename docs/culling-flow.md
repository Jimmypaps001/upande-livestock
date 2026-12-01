# Culling flow (sale route)

States, fields and the order live in ONE place: `serverscripts/common/culling.py`
(`STATUSES`, `OPEN`, `SALE_CHAIN`, `step_after`, `after_ceo`, `next_after_vet`, `TRAIL`).
Endpoints read their next status from there, never from literals. To branch the chain
(for example an insurance-claim route out of the vet's verdict) add or reroute a step in
`SALE_CHAIN` / `next_after_vet` and add the endpoint; the board, the trail and the
guards follow.

## The sale chain

| Status (`custom_review_status`) | Who acts | Endpoint (`serverscripts/culling/`) | Next |
|---|---|---|---|
| Draft | Livestock Manager | `send_for_ceo_approval` (one email, "Culling proposal", listing the cows and key stats) | Awaiting CEO |
| Awaiting CEO | Livestock CEO | `ceo_approve_cull` (tags the Animal "Approved for culling") | Awaiting Vet |
| Awaiting Vet | Livestock Vet | `vet_verdict` ("Not fit for sale" -> Rejected) | Awaiting Approval |
| Awaiting Approval | Livestock Manager | `approve_cull`: buyer is a picked Customer, price settled, a DRAFT Sales Invoice is created; the CEO is emailed "Sale value to approve" | Awaiting CEO Value |
| Awaiting CEO Value | Livestock CEO | `ceo_approve_value`: approves the price on the draft ("Approved value"); Accounts is told | Awaiting Payment |
| Awaiting Payment | Accounts (ERPNext), then Manager | Accounts submits the invoice and records a Payment Entry; the manager signs and calls `generate_delivery_note` once it is Paid | Awaiting CEO Signature |
| Awaiting CEO Signature | Livestock CEO | `sign_disposal_form`: signs, Delivery Note submitted, then `post_cull.post_case` | Posted |

`reject_cull` (CEO, vet or manager, with a reason) closes a case from any state before
payment, clears the animal's tag and deletes a still-draft invoice; a submitted invoice
must be cancelled in Accounts first. Disposal, Gift and Mortality keep their short routes
(`FIRST_GATE`, `next_after_vet`) and are unchanged. A backdated sale posts no money, so it
keeps the old short route (approve -> Approved -> `post_cull`).

Open sale cases from before this flow are put back at Awaiting CEO by the patch
`sale_cases_start_at_the_ceo`.

## Emails to the CEO (sent at once)

Three steps ask the Livestock CEO for something, and each sends one email plus a bell entry
(`signing.request_signature` -> `common/notify_mail.deliver`; wording in `common/cull_mail`):

| Step | Subject | Says |
|---|---|---|
| `send_for_ceo_approval` | Culling proposal: NAME (tag) / N animals | who proposed and when; per animal: route, herd, age, lactation/yield, health, cost/output per day, reason (insured: sum insured) |
| `approve_cull` (sale) | Sale value to approve: NAME — value | animal, herd, reason, buyer, sale value, draft invoice, who agreed it |
| `generate_delivery_note` / claim decided | Disposal form (record) to sign: NAME | animal, reason, buyer, sale amount, invoice, delivery note (or the claim and amount approved) |

Every email ends with a button to the desk Approvals page (`/livestock_app#/approvals` on the site's own
host). Recipients: enabled desk users holding **Livestock CEO** with a valid email address; a System
Manager is not emailed in the CEO's place. No holder at all stops the step (nobody could answer it).

**Immediate, not queued.** The email is queued inside the step's transaction and sent over SMTP the
moment that transaction commits (`frappe.db.after_commit`), so it leaves within the request, not when
the scheduler next flushes the queue. Sending after the commit means a mail failure can never undo the
approval; a failed send stays in the Email Queue (Not Sent) and the scheduler retries it, and the
failure is in the Error Log. The step's answer carries `emailed` and `mail_warning`; the desk shows the
warning when no email could go: no outgoing Email Account on the site (Frappe cannot even queue one
then) or no CEO with an email address. Accounts' "draft invoice to submit" alert goes the same way.

## Guards (all server side; the desk and phone only hide what a role cannot do)

- Vet verdict needs the CEO's approval; buyer and invoice need the vet's "Fit for sale".
- The Sales Invoice cannot be submitted before the CEO approved the value
  (`Sales Invoice.before_submit` -> `culling.assert_invoice_may_submit`).
- No Delivery Note before the invoice is submitted and Paid (`disposal_flow.make_delivery_note`);
  a Delivery Note carrying a disposal cannot be submitted unpaid either
  (`Delivery Note.before_submit`).
- The CEO cannot sign without the manager's signature, a Delivery Note and a paid invoice.
- A sale is posted ONLY by the CEO's signature (`post_cull` refuses it; `Livestock Disposal.before_submit`
  refuses a submit from the form). On signing, in one transaction: she moves to the Culled herd,
  the Disposal is submitted (status final, `disabled = 1`), the case is Posted. A failure leaves
  her on the farm, waiting for the signature.

## ERPNext defaults used, and where we extend them

- **Invoice**: ERPNext `make_sales_invoice` for the Asset (`disposal/sell_livestock_asset`). Submitting
  it is what sells the Asset (status Sold, gain/loss booked), which is why submit waits for the CEO's
  value. The disposal's `on_submit` does not raise a second invoice when one exists.
  An animal with no Asset cannot be invoiced and is refused at the buyer step.
- **Paid**: ERPNext's own Payment Entry against the invoice; Paid = submitted and outstanding cleared
  (`disposal_form.invoice_state`). Nothing is stored beside it. M-Pesa buyers: the existing rule stands
  (no mode of payment on the invoice); any Payment Entry, M-Pesa or other, settles it.
  The insurance sale gate (`loss.sale_gate_message`) is checked when the invoice is drafted.
- **Delivery Note**: ERPNext `make_delivery_note` mapper on the submitted invoice. Extended with the
  Disposal Approval Form fields (below). A site that makes extra Delivery Note fields mandatory
  (vehicle, departing time...) does not block this note: it is inserted and submitted with
  `ignore_mandatory`.

## The Disposal Approval Form

Custom fields on Delivery Note (declared in `common/disposal_form.delivery_note_fields`, applied on
`after_migrate`), shown only when `custom_livestock_disposal` is set. Print Format
**Disposal Approval Form** (`upande_livestock/print_format/disposal_approval_form`), a copy of the paper
form. The Westwood Dairies logo is read from the Company's logo (Company "Westwood Dairies Limited" has
none set today); otherwise a dashed slot is printed. Set the company logo and it appears.

Fetched, not typed (`disposal_form.form_values`): name, burn number, ear tag, date of joining herd, cost
of acquisition, lactation status, lactation/weekly average yield, health status (open Health Cases),
reason, recommended value (book value), bid value (price agreed), approved value (invoice total, as
approved by the CEO), buyer, manager and CEO names, accountant block (from the Payment Entry: amount,
receipt/reference, mode, bank, date). Deformities defaults to "None" and health, deformities, reason
stay editable. Per-animal milk is not recorded, so the two yield lines are the HERD's average per cow
(or the animal finances figures) and say so. The accountant and security fields stay editable after
submit so they can be filled at the desk and the gate.

## Signing

`serverscripts/common/signing.py` is the one seam: `request_signature`, `record_signature`, `verify`.
Today a signature is a Frappe **Signature** field (a PNG drawn on a canvas, stored as a data URL): the
manager draws on the Culling page, the CEO on the Approvals page ("Sign disposal form"), the accountant
and security on the Delivery Note form in the desk. ERPNext has no e-signature of its own and the
Signature field is a drawn mark, not a legally certified signature. To plug in a certified provider,
change `signing.py` (request: start an envelope; record: store the provider's receipt beside the
field; verify: check its proof) and swap `components/culling/SignaturePad.tsx`; no flow code changes.

## Where it shows

- Desk: Culling page (queue, each step only for the role that can act, trail on each case) and the
  CEO-only **Approvals** page (`ceo_approvals`: photo, key stats, daily cost vs output with a
  breakdown from `animals/animal_finances`, falling back to herd averages; "Confirm & approve for
  culling", reject with reason, "Approve sale value", "Sign disposal form").
- Animal page: "Culling trail" card (`cull_trail`) and the Animal field "Approved for culling".
- Role **Livestock CEO** (patch `ensure_livestock_ceo_role`; read on every livestock doctype, read and
  write on Livestock Disposal, read on Item/BOM/Work Order; sees the whole desk app plus Approvals).

## The insurance claim routes (flow "Claim")

ONE flow replaces last week's "Record a loss" card, Loss scenarios page and Insurance claims page. An
insured animal identified for disposal is opened as a **Claim** case (Open a case -> "Claim the insurance",
offered only when Upande Asset says she is under cover). Order and statuses are `CLAIM_CHAIN` /
`CLAIM_BRANCHES` in `common/culling.py`; the claim itself is Upande Asset's Insurance Claim
(`common/claims.py`).

| Status | Who acts | Endpoint | Next |
|---|---|---|---|
| Draft | Livestock Manager | `send_for_ceo_approval` | Awaiting CEO |
| Awaiting CEO | Livestock CEO | `ceo_approve_cull` | Awaiting Vet |
| Awaiting Vet | Livestock Vet | `vet_verdict` (only "Recommends disposal") | Awaiting Claim |
| Awaiting Claim | Livestock Accountant | A: `raise_disposal_claim` (Total Loss, sum insured) | Insurance Claimed |
| | Accountant or Manager | B: `confirm_insurer_death` (cause from the mortality list) | Death Confirmed |
| Death Confirmed | Livestock Manager | `start_salvage` (the sale steps, from the buyer on) | Awaiting Approval ... |
| | Accountant | `raise_disposal_claim` with no salvage (ends like A) | Insurance Claimed |
| Insurance Claimed | Accountant | `settle_disposal_claim` (insurer approved: asset scrapped, claim approved; or rejected) | Awaiting CEO Signature / Rejected |
| Awaiting CEO Signature | Livestock CEO | `sign_disposal_form` | Posted |

* **A recorded death of an insured animal** (record_mortality / post_cull) opens a Claim case at **Death Confirmed**
  (or moves her open Claim case there), with the cause and date, waiting for the Accountant. No legacy
  Livestock Insurance Claim is drafted any more; old ones stay readable. An uninsured death opens nothing.
* **Claim amount = sum insured - salvage sale**, worked out in `claims.claim_amount`, never typed. No
  salvage: Total Loss for the sum insured. Salvage: an **Impairment** claim for the shortfall, raised by the
  accountant once the CEO approved the salvage value (the invoice total). Impairment is the type Upande Asset
  lets sit beside a sale; Total Loss insists the Asset is scrapped first, which a sale rules out.
* Route A/B-without-salvage: nothing is sold, so there is **no delivery note**. The CEO signs the disposal
  record itself (`custom_ceo_signature` on the Livestock Disposal, through `common/signing.py`).
* The animal leaves (Culled herd, disabled) on the CEO's signature, as in every flow. History reads
  "Culled - disposed" or, for route B with a sale, "Culled - disposed - salvaged".
* The claim moving in Upande Asset (approved, rejected, cancelled) moves its case (`claims.sync_case`, the
  Insurance Claim doc events), so Accounts approving it there does the same as settling it here.
* The sale gate (`loss.sale_gate_message`, Livestock Settings "Sale of an insured animal waits for") now looks at
  the animal's open Claim case.
* Last week's Livestock Loss records are carried over by the patch `migrate_losses_to_claims`
  (Loss and Loss Scenario doctypes stay as read-only history; nothing reads them).
* What Accounts must set on live for claims to approve: Asset Settings -> company defaults ->
  `claim_recoverable_account` (a Payable-type account), `claim_recovery_income_account`,
  `claim_shortfall_account`; and incident types / required claim documents as they already exist.
