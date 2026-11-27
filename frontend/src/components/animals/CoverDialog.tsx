import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Notice } from "@/components/feeding/Notice";
import { PolicyDocumentDialog } from "@/components/animals/PolicyDocumentDialog";
import { can } from "@/lib/can";
import { bootstrap, isError } from "@/lib/frappe";
import { getCoverForm, readFileBase64, saveAnimalCover, type CoverForm, type PolicyDocument } from "@/lib/insurance";

/** Accounts and the Livestock Manager enter or change cover (the server's `cover` flag); everyone else never sees the buttons. */
export function canEnterCover(roles: string[] = bootstrap().roles): boolean {
  return can.flag("cover", bootstrap().can, roles);
}

const EMPTY = { policy_number: "", insurer: "", policy_type: "", start: "", end: "", sum: "", premium: "", deductible: "", notes: "" };

/**
 * Add, or edit, an animal's insurance cover as an Upande Asset Insurance Policy.
 * With several `animals` it makes ONE policy covering them all (adding only).
 * `readOnly` shows the current cover and its document without changing anything.
 */
export function CoverDialog({
  open,
  onOpenChange,
  animals,
  readOnly = false,
  onSaved,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  animals: string[];
  readOnly?: boolean;
  onSaved?: () => void;
}) {
  const many = animals.length > 1;
  const animal = animals[0];
  const [form, setForm] = useState<CoverForm | null>(null);
  const [v, setV] = useState(EMPTY);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [viewing, setViewing] = useState<PolicyDocument | null>(null);

  useEffect(() => {
    if (!open || !animal) return;
    setError(null);
    setDone(false);
    setFile(null);
    setForm(null);
    void getCoverForm(animal).then((r) => {
      if (isError(r)) {
        setError(r.error);
        return;
      }
      setForm(r);
      const c = many ? null : r.current;
      setV(
        c
          ? {
              policy_number: c.policyNumber ?? "",
              insurer: c.insurer ?? "",
              policy_type: c.policyType ?? "",
              start: c.start,
              end: c.end,
              sum: c.sumInsured != null ? String(c.sumInsured) : "",
              premium: String(c.premium || ""),
              deductible: String(c.deductible || ""),
              notes: c.notes,
            }
          : { ...EMPTY, policy_type: r.defaultType ?? "" },
      );
    });
  }, [open, animal, many]);

  const current = many ? null : (form?.current ?? null);
  // An expired cover is replaced, not edited.
  const editing = !!current && form?.state !== "expired";
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setV((p) => ({ ...p, [k]: e.target.value }));

  async function submit() {
    setBusy(true);
    setError(null);
    let doc: { name: string; content: string } | undefined;
    try {
      doc = file ? await readFileBase64(file) : undefined;
    } catch {
      setBusy(false);
      setError("The policy document could not be read.");
      return;
    }
    const num = (s: string) => (s === "" ? undefined : Number(s));
    const r = await saveAnimalCover({
      ...(editing ? { policy: current!.policy, animal } : { animals }),
      policy_number: v.policy_number.trim(),
      insurer: v.insurer.trim(),
      policy_type: v.policy_type || undefined,
      start: v.start,
      end: v.end,
      sum_insured: num(v.sum),
      premium: num(v.premium),
      deductible: num(v.deductible),
      notes: v.notes,
      file: doc,
    });
    setBusy(false);
    if (isError(r)) {
      setError(r.error);
      return;
    }
    setDone(true);
    onSaved?.();
  }

  const missing = !v.policy_number.trim() || !v.insurer.trim() || !v.start || !v.end;
  const title = readOnly ? "Insurance cover" : editing ? "Edit insurance details" : "Add insurance details";
  const field = (id: string, label: string, props: Record<string, unknown> = {}) => (
    <div className="grid gap-1">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} disabled={readOnly} {...props} />
    </div>
  );

  return (
    <>
      <Dialog open={open && !viewing} onOpenChange={onOpenChange}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>
              {many ? `One policy covering ${animals.length} animals.` : animal}
              {editing && current && current.animalsOnPolicy > 1 && ` This policy covers ${current.animalsOnPolicy} animals; changes to its terms apply to all of them.`}
            </DialogDescription>
          </DialogHeader>
          {error && <Notice tone="error">{error}</Notice>}
          {done && <Notice tone="ok">Cover saved.</Notice>}
          {form && !form.available && <Notice tone="info">Upande Asset's insurance is not installed on this site.</Notice>}
          {form && !form.asset && !many && <Notice tone="info">This animal is not on the fixed-asset register, so it cannot be insured.</Notice>}
          <div className="grid max-h-[65vh] gap-3 overflow-y-auto pr-1">
            {field("cover-insurer", "Insurer", { value: v.insurer, onChange: set("insurer"), list: "cover-insurers" })}
            <datalist id="cover-insurers">{(form?.insurers ?? []).map((i) => <option key={i} value={i} />)}</datalist>
            {field("cover-number", "Policy number", { value: v.policy_number, onChange: set("policy_number") })}
            <div className="grid gap-1">
              <Label htmlFor="cover-type">Policy type</Label>
              <select
                id="cover-type"
                disabled={readOnly || editing}
                className="h-9 rounded-md border border-input bg-background px-3 text-sm"
                value={v.policy_type}
                onChange={set("policy_type")}
              >
                {(form?.policyTypes ?? []).map((t) => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-2 gap-3">
              {field("cover-start", "Cover starts", { type: "date", value: v.start, onChange: set("start") })}
              {field("cover-end", "Cover ends", { type: "date", value: v.end, onChange: set("end") })}
            </div>
            <div className="grid grid-cols-3 gap-3">
              {field("cover-sum", "Sum insured", { type: "number", min: "0", value: v.sum, onChange: set("sum"), placeholder: "book value" })}
              {field("cover-premium", "Premium", { type: "number", min: "0", value: v.premium, onChange: set("premium"), disabled: readOnly || !!current?.premiumLocked })}
              {field("cover-deductible", "Deductible", { type: "number", min: "0", value: v.deductible, onChange: set("deductible") })}
            </div>
            <div className="grid gap-1">
              <Label htmlFor="cover-notes">Notes</Label>
              <textarea
                id="cover-notes"
                disabled={readOnly}
                className="min-h-16 rounded-md border border-input bg-background px-3 py-2 text-sm"
                value={v.notes}
                onChange={set("notes")}
              />
            </div>
            <div className="grid gap-1">
              <Label htmlFor="cover-file">Policy document (PDF or image)</Label>
              {!readOnly && (
                <input
                  id="cover-file"
                  type="file"
                  accept=".pdf,.png,.jpg,.jpeg,.webp,application/pdf,image/*"
                  className="text-sm"
                  onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                />
              )}
              {current?.document && (
                <button
                  type="button"
                  className="w-fit text-[12.5px] underline"
                  onClick={() => setViewing(current.document)}
                >
                  View document ({current.document.name})
                </button>
              )}
              {readOnly && !current?.document && <p className="text-[12.5px] text-[var(--sd-muted)]">No document attached.</p>}
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)}>
              {done || readOnly ? "Close" : "Cancel"}
            </Button>
            {!done && !readOnly && (
              <Button disabled={busy || missing || !form?.available || (!form?.asset && !many)} onClick={() => void submit()}>
                {busy ? "Saving…" : editing ? "Save changes" : "Save cover"}
              </Button>
            )}
          </div>
        </DialogContent>
      </Dialog>
      <PolicyDocumentDialog doc={viewing} onClose={() => setViewing(null)} />
    </>
  );
}
