import { useCallback, useEffect, useMemo, useState } from "react";
import { Notice } from "@/components/feeding/Notice";
import { Figure, FigureRow } from "@/components/Figure";
import { useToast } from "@/components/Toast";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Picker } from "@/components/ui/picker";
import { ageLabel, feedCalfMilk, feedMilkOptions, previewQuantities, type FeedMilkOptions, type QuantityMode } from "@/lib/feed-milk";
import { isError } from "@/lib/frappe";
import { cn, fmt } from "@/lib/utils";

/**
 * Feed milk: colostrum to the calves that get it.
 *
 * Not a flat herd ration: the person PICKS the calves (filter by herd, search,
 * select the lot or one by one) and says how much each gets, or the total to
 * share, or "by weight" from the body-weight percentage in Settings. The server
 * issues the colostrum from its store and writes one Feeding record per calf, so
 * each calf carries her own cost.
 */
const MODES: { key: QuantityMode; label: string }[] = [
  { key: "each", label: "Each calf gets" },
  { key: "total", label: "Total, shared" },
  { key: "weight", label: "By body weight" },
];

export function FeedMilk({ employee, blocked, date }: { employee?: string; blocked: string | null; date: string }) {
  const toast = useToast();
  const [opts, setOpts] = useState<FeedMilkOptions | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [herd, setHerd] = useState("");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [mode, setMode] = useState<QuantityMode>("each");
  const [amount, setAmount] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const r = await feedMilkOptions();
    if (isError(r)) setError(r.error);
    else { setError(null); setOpts(r); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const kind = opts?.kinds[0];
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (opts?.calves ?? []).filter(
      (c) => (!herd || c.herd === herd) && (!needle || `${c.label} ${c.name}`.toLowerCase().includes(needle)),
    );
  }, [opts, herd, q]);
  const chosen = useMemo(() => (opts?.calves ?? []).filter((c) => picked.has(c.id)), [opts, picked]);
  const qty = previewQuantities(chosen, mode, parseFloat(amount) || 0);
  const total = qty ? Object.values(qty).reduce((a, b) => a + b, 0) : 0;
  const short = kind ? total > kind.stock_kg : false;

  const toggle = (id: string) =>
    setPicked((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const allShown = shown.length > 0 && shown.every((c) => picked.has(c.id));
  const toggleShown = () =>
    setPicked((s) => { const n = new Set(s); shown.forEach((c) => (allShown ? n.delete(c.id) : n.add(c.id))); return n; });

  async function submit() {
    if (!qty) return;
    setBusy(true);
    const r = await feedCalfMilk({
      kind: "Colostrum",
      animals: chosen.map((c) => c.id),
      per_animal: qty,
      posting_date: date,
      employee: employee || undefined,
    });
    setBusy(false);
    if (isError(r)) { toast(r.error, "error"); return; }
    toast(`Fed ${fmt(r.total_kg)} kg of colostrum to ${r.calves} calf${r.calves === 1 ? "" : "ves"}.`, "ok");
    setPicked(new Set());
    setAmount("");
    void load();
  }

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!opts) return <p className="text-[13px] text-[var(--sd-muted)]">Looking…</p>;
  const disabled = busy || !!blocked || !qty || short;

  return (
    <div className="flex flex-col gap-5" data-testid="feed-milk">
      <FigureRow>
        <Figure label="Colostrum in stock" value={fmt(kind?.stock_kg ?? 0)} unit="kg" hint={kind?.warehouse ?? "No colostrum store set"} />
        <Figure label="Calves picked" value={String(chosen.length)} hint={`${shown.length} shown of ${opts.calves.length}`} />
        <Figure label="To be given" value={qty ? fmt(total) : "—"} unit="kg" hint={short ? "More than the store holds" : undefined} />
      </FigureRow>
      {kind && !kind.ready && <Notice tone="info">Set the milk item and the colostrum warehouse in Settings, Dairy.</Notice>}

      <div className="flex flex-wrap items-end gap-4">
        <div className="flex w-56 flex-col gap-1.5">
          <Label className="text-[var(--sd-muted)]">Herd</Label>
          <Picker value={herd} onChange={setHerd} clearable clearLabel="Every herd"
            options={opts.herds.map((h) => ({ value: h.name, label: h.label }))} placeholder="Every herd" />
        </div>
        <div className="flex w-56 flex-col gap-1.5">
          <Label htmlFor="calf-search" className="text-[var(--sd-muted)]">Search</Label>
          <Input id="calf-search" placeholder="Tag or name" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Button variant="outline" size="sm" onClick={toggleShown} disabled={!shown.length}>
          {allShown ? "Unpick those shown" : "Pick all shown"}
        </Button>
      </div>

      <ul className="grid max-h-80 gap-1 overflow-y-auto rounded-md border border-[var(--sd-line)] p-2 sm:grid-cols-2 lg:grid-cols-3" aria-label="Calves">
        {shown.length === 0 && <li className="text-[13px] text-[var(--sd-muted)]">No calves match.</li>}
        {shown.map((c) => (
          <li key={c.id} className={cn("flex items-center gap-2 rounded px-2 py-1", picked.has(c.id) && "bg-[var(--sd-bg-soft)]")}>
            <input id={`calf-${c.id}`} type="checkbox" checked={picked.has(c.id)} onChange={() => toggle(c.id)} />
            <label htmlFor={`calf-${c.id}`} className="min-w-0 flex-1 truncate text-[13px]">
              {c.label}{c.name && c.name !== c.label ? <span className="text-[var(--sd-quiet)]"> · {c.name}</span> : null}
              <span className="block text-[11px] text-[var(--sd-quiet)]">
                {c.herd_label} · {ageLabel(c.age_days)}{c.weight_kg ? ` · ${c.weight_kg} kg` : ""}
              </span>
            </label>
            {qty && picked.has(c.id) && <span className="text-[12px] tabular-nums">{qty[c.id]} kg</span>}
          </li>
        ))}
      </ul>

      <div className="flex flex-wrap items-end gap-4">
        <div role="group" aria-label="How much" className="flex gap-1.5">
          {MODES.map((m) => (
            <button key={m.key} type="button" aria-pressed={mode === m.key} onClick={() => setMode(m.key)}
              className={cn("h-8 rounded-full border px-3 text-[12.5px] font-medium",
                mode === m.key ? "border-sky-600 bg-sky-600 text-white" : "border-[var(--sd-line)] text-[var(--sd-muted)] hover:bg-[var(--sd-bg-soft)]")}>
              {m.label}
            </button>
          ))}
        </div>
        {mode !== "weight" && (
          <div className="flex w-40 flex-col gap-1.5">
            <Label htmlFor="milk-amount" className="text-[var(--sd-muted)]">{mode === "each" ? "kg per calf" : "Total kg"}</Label>
            <Input id="milk-amount" type="number" min={0} step="any" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </div>
        )}
        <Button onClick={submit} disabled={disabled}>{busy ? "Feeding…" : "Feed colostrum"}</Button>
        {mode === "weight" && chosen.length > 0 && !qty && (
          <span className="text-[12.5px] text-[var(--sd-muted)]">A picked calf has no weight, or the body-weight percentage is not set.</span>
        )}
      </div>
    </div>
  );
}
