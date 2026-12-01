import { useCallback, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { FeedMilk } from "@/components/feeding/FeedMilk";
import { FeedDay } from "@/components/feeding/FeedDay";
import { DayStatus } from "@/components/feeding/DayStatus";
import { ManualConfig } from "@/components/feeding/ManualConfig";
import { ManufactureAll } from "@/components/feeding/ManufactureAll";
import { Mark, Notice, Pill } from "@/components/feeding/Notice";
import { SessionControl } from "@/components/feeding/SessionControl";
import { StateChip } from "@/components/feeding/SessionChips";
import {
  choiceLabel,
  defaultChoice,
  needsOverride,
  overrideSentence,
  allowedChoices,
  secondSessionDue,
  type SessionChoice,
} from "@/lib/feed-sessions";
import { PostingDate } from "@/components/feeding/PostingDate";
import { RecipePicker, recipeLabel } from "@/components/feeding/RecipePicker";
import { RequirementTable, shortLines } from "@/components/feeding/RequirementTable";
import { Figure, FigureRow } from "@/components/Figure";
import { OperatorField } from "@/components/events/OperatorField";
import { Page, PageHeading } from "@/components/PageShell";
import { useToast } from "@/components/Toast";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Picker } from "@/components/ui/picker";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { can } from "@/lib/can";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { bootstrap, isError } from "@/lib/frappe";
import { canMix } from "@/lib/roles";
import { routeHash } from "@/lib/router";
import {
  feedDayStatus,
  DEFAULT_FEED_TYPES,
  feedOptions,
  type FeedModeKey,
  type FeedTypes,
  feedingProgram,
  herdRecipes,
  feedBatches,
  manualFeed,
  type BatchPlan,
  type FeedLine,
  manualRowsDirty,
  manufactureFeed,
  runKg,
  runRationQty,
  seedRowsFromRecipe,
  type FeedDayStatus,
  type FeedingProgram,
  type HerdOption,
  type ManualRow,
  type Recipe,
} from "@/lib/feeding";
import { useOperator, VIEW_ONLY_MESSAGE } from "@/lib/operator";
import { usePostingDay } from "@/lib/posting-day";
import { fmt, num, todayISO } from "@/lib/utils";

/** What the page says when a run was fed but the stores could not cover it.
 *  Only what was fed: the draft itself — what is short, where it waits — is
 *  announced for every page alike (lib/stock-drafts), so saying it here too
 *  would put the same sentence on screen twice. */
function waitingSentence(r: { produced_qty: number; uom: string; work_order: string }, herd: string) {
  return `Fed ${fmt(r.produced_qty)} ${r.uom || ""} to ${herd} and recorded on Work Order ${r.work_order}.`;
}

/**
 * Feeding: where feed is MIXED and ISSUED — one herd at a time below, or every
 * herd still owed feed at once with Manufacture all in the header.
 *
 * Recipes are not designed here. What a herd normally eats is the Ration
 * Editor's; this page mixes that recipe, or a previously used one, and its
 * Manual configuration tunes today's mix only (a forage swapped, a line
 * trimmed) without touching the herd's standing ration.
 */
export function Feeding() {
  const [herds, setHerds] = useState<HerdOption[]>([]);
  const [herd, setHerd] = useState("");
  const [program, setProgram] = useState<FeedingProgram | null>(null);
  const [day, setDay] = useState<FeedDayStatus | null>(null);
  // Blank means "as before": every configured feed store, in order.
  const [fromStore, setFromStore] = useState("");
  // Per ingredient: the silage from a pit, the concentrate from the mixing
  // store, each with its own batch. Blank means "as the engine chose".
  const [lineStore, setLineStore] = useState<Record<string, string>>({});
  const [lineBatch, setLineBatch] = useState<Record<string, string>>({});
  const [plans, setPlans] = useState<Record<string, BatchPlan>>({});
  const [loading, setLoading] = useState(false);
  /** Whatever the server last said when the page itself could not load —
   *  that stays on the page. What a RUN answers is said in a toast, at the
   *  bottom, where the button is: nobody should scroll up to learn whether
   *  the feed went out. Never reworded — see components/feeding/Notice. */
  const [failure, setFailure] = useState<string | null>(null);
  const toast = useToast();
  // Who gave the feed. The run is attributed to them — and on a login with no
  // Employee (Administrator, a shared tablet) nothing posts without one.
  const who = useOperator();
  // Which tabs Livestock Settings > Feed types shows on the desk.
  const [feedTypes, setFeedTypes] = useState<FeedTypes>(DEFAULT_FEED_TYPES);
  const [typesKnown, setTypesKnown] = useState(false);
  // A user with no Employee who cannot pick one records nothing.
  const blocked = who.viewOnly ? VIEW_ONLY_MESSAGE : null;

  /**
   * The day this page posts against — one decision, at the top, for both tabs.
   *
   * It used to be two separate controls buried in the two forms, which meant
   * the operator could set the system tab to a past day and leave the manual
   * tab on today without either screen saying so. There is one date now, and
   * the switch above it says which mode the whole page is in.
   */
  const [backdating, setBackdating] = useState(false);
  const [postDate, setPostDate] = useState(todayISO());

  // System tab
  const [portion, setPortion] = useState(0.5);
  // Past a full day is a manager's override: anyone else is offered only what
  // the day still allows, and a herd already fed offers no Mix at all.
  const allowedNow = allowedChoices(day?.session, !!day?.session?.can_override);
  useEffect(() => {
    const want = portion === 1 ? "Full" : "Half";
    if (allowedNow.length > 0 && !allowedNow.includes(want)) setPortion(allowedNow[0] === "Full" ? 1 : 0.5);
  }, [allowedNow.join(","), portion]); // eslint-disable-line react-hooks/exhaustive-deps
  const [mixing, setMixing] = useState(false);
  // The group's kilos as weighed, on a farm that does not feed by head count.
  // Seeded with the suggestion (head count x per head x portion) and then the
  // operator's: what they type is what is mixed.
  const [systemTotal, setSystemTotal] = useState("");
  const [manualTotal, setManualTotal] = useState("");

  // Manual tab — seeded once per herd (and once per recipe pick), then the
  // operator's edits are left alone: re-seeding on every refresh would wipe a
  // half-typed recipe under their fingers.
  const [manualRows, setManualRows] = useState<ManualRow[] | null>(null);
  const [manualSeed, setManualSeed] = useState<ManualRow[] | null>(null);
  const [manualHerd, setManualHerd] = useState<string | null>(null);
  const [manualHeads, setManualHeads] = useState("");
  const [manualBusy, setManualBusy] = useState(false);

  // The recipe picker, shared by both tabs so a choice on one is the same
  // choice on the other. `standingBom` is the herd's normal ration —
  // `herd_recipes`' default — and `selectedBom` is whichever recipe (standing
  // or previously tuned) is currently in play.
  const [recipes, setRecipes] = useState<Recipe[]>([]);
  const [standingBom, setStandingBom] = useState("");
  const [selectedBom, setSelectedBom] = useState("");

  useEffect(() => {
    feedOptions().then((r) => {
      if (isError(r)) {
        setFailure(r.error);
        return;
      }
      setHerds(r.herds || []);
      if (r.feed_types) setFeedTypes(r.feed_types);
      setTypesKnown(true);
    });
  }, []);

  const load = useCallback(
    async (name: string, seedManual: boolean) => {
      if (!name) {
        setProgram(null);
        setDay(null);
        setRecipes([]);
        setStandingBom("");
        return;
      }
      setLoading(true);
      setFailure(null);
      // The day's state travels with the programme: the farm feeds twice, so
      // "what does this herd need" is not the question at the trough. The
      // recipe list travels with it too — both tabs' pickers read from the
      // same fetch, so there is never a second round trip to seed the manual
      // tab's rows once a recipe is chosen.
      const [p, d, rec] = await Promise.all([
        feedingProgram(name),
        feedDayStatus(name),
        herdRecipes(name),
      ]);
      setLoading(false);
      if (isError(p)) {
        setProgram(null);
        setDay(null);
        setFailure(p.error);
        return;
      }
      setProgram(p);
      const dayStatus = isError(d) ? null : d;
      setDay(dayStatus);
      // The suggested portion is snapped to the nearer of the two the switch
      // offers: the server may answer 0.37 for a herd already part-fed, and
      // this screen never shows a decimal.
      const suggested = dayStatus?.suggested_portion ?? 1;
      setPortion(
        dayStatus?.session
          ? defaultChoice(dayStatus.session) === "Half" ? 0.5 : 1
          : suggested > 0 && suggested <= 0.5 ? 0.5 : 1,
      );

      // The recipe list refreshes on every load (e.g. a fresh tune just
      // minted shows up next time), but only a herd switch — never a mere
      // refresh after a run — resets which recipe is selected and re-seeds
      // the manual rows. That reset is unconditional here because it is a
      // different herd: there is nothing from the previous herd worth
      // protecting.
      if (isError(rec)) {
        setRecipes([]);
        setStandingBom("");
        if (seedManual) {
          setSelectedBom("");
          setManualRows(null);
          setManualSeed(null);
          setManualHerd(p.herd);
          setManualHeads(String(p.heads || ""));
        }
        return;
      }
      setRecipes(rec.recipes || []);
      setStandingBom(rec.standing_bom);
      if (seedManual) {
        const standing =
          rec.recipes.find((r) => r.bom_no === rec.standing_bom) || rec.recipes[0];
        setSelectedBom(rec.standing_bom);
        const seeded = standing ? seedRowsFromRecipe(standing) : [];
        setManualRows(seeded);
        setManualSeed(seeded);
        setManualHerd(p.herd);
        setManualHeads(String(p.heads || ""));
      }
    },
    [],
  );

  function chooseHerd(name: string) {
    setHerd(name);
    load(name, true);
  }

  /** Live mode always posts today, whatever the field last held. */
  // Live sends no date: the server dates it by its own today, which a browser
  // in another time zone does not share.
  const effectiveDate = backdating ? postDate : "";
  // For showing which day's figures these are; never sent.
  const postingDay = usePostingDay();
  const shownDate = effectiveDate || postingDay?.today || todayISO();

  const selectedRecipe = recipes.find((r) => r.bom_no === selectedBom) || null;
  const usingStandingRecipe = !selectedBom || selectedBom === standingBom;

  /**
   * The picker's onChange, shared by both tabs.
   *
   * Re-seeding is silent when the manual rows still match what was last
   * seeded — there is nothing to lose. Once the operator has typed something
   * different, switching recipes asks first: this moves real stock, and a
   * hand-tuned quantity discarded without warning is exactly the mistake the
   * confirm is here to catch. Cancelling leaves the selection and the rows
   * exactly as they were.
   */
  function chooseRecipe(bomNo: string) {
    if (bomNo === selectedBom) return;
    const recipe = recipes.find((r) => r.bom_no === bomNo);
    if (!recipe) return;
    if (manualRowsDirty(manualRows, manualSeed)) {
      const ok = window.confirm(
        `Switching to "${recipeLabel(recipe)}" replaces the quantities you've entered with that ` +
          "recipe's own amounts. Continue?",
      );
      if (!ok) return;
    }
    setSelectedBom(bomNo);
    const seeded = seedRowsFromRecipe(recipe);
    setManualRows(seeded);
    setManualSeed(seeded);
  }

  /** What the rule would take per line, so the Batch column can show it and
   *  the operator can change it before anything posts. */
  const loadPlans = useCallback(
    async (lines: FeedLine[]) => {
      const want = lines
        .map((l) => ({
          item_code: l.item_code,
          qty: l.required_qty,
          warehouse: lineStore[l.item_code] || fromStore || l.source_warehouse || "",
        }))
        .filter((l) => l.warehouse);
      if (!want.length) return;
      const r = await feedBatches(want);
      if (isError(r)) return;
      setPlans(Object.fromEntries(r.lines.map((p) => [p.item_code, p])));
    },
    [lineStore, fromStore],
  );

  // Open with the fullest store already chosen for every line, so the page
  // arrives at the answer an operator would have picked rather than at a blank
  // "as chosen". `locations` is sorted by what each store holds, so the first
  // is the fullest; the batch proposal follows from that choice below.
  useEffect(() => {
    if (!program?.lines?.length) return;
    setLineStore((current) => {
      const next = { ...current };
      let changed = false;
      for (const l of program.lines) {
        if (next[l.item_code]) continue;
        const fullest = (l.locations ?? [])[0]?.warehouse || l.source_warehouse;
        if (fullest) {
          next[l.item_code] = fullest;
          changed = true;
        }
      }
      return changed ? next : current;
    });
  }, [program?.lines]);

  useEffect(() => {
    if (program?.lines?.length) void loadPlans(program.lines);
  }, [program?.lines, loadPlans]);

  async function mixAndFeed() {
    if (!program) return;
    // More than a day is a manager's confirmed override; others get the refusal.
    const choice: SessionChoice = portion === 1 ? "Full" : "Half";
    const sess = day?.session;
    let override = false;
    if (needsOverride(choice, sess)) {
      if (!sess?.can_override) {
        toast(`${sess?.label ?? "This herd"} is already fed. Only a manager can feed more than a full day.`, "error");
        return;
      }
      if (!window.confirm(`${overrideSentence(choice, sess)} Feed it anyway?`)) return;
      override = true;
    }
    if (!byHeadCount && num(systemTotal) <= 0) {
      toast("Enter the kilos this group was given.", "error");
      return;
    }
    setMixing(true);
    // The System tab always runs through manufactureFeed, standing ration or
    // a previously-used recipe alike — bom_no carries the picker's choice,
    // and manufacture_feed.py validates it against the herd. No hand-tuning
    // happens on this tab, so nothing here ever goes through manualFeed.
    const r = await manufactureFeed({
      source_warehouse: fromStore || undefined,
      source_by_item: Object.keys(lineStore).length ? JSON.stringify(lineStore) : undefined,
      batch_by_item: Object.keys(lineBatch).length ? JSON.stringify(lineBatch) : undefined,
      herd: program.herd,
      portion,
      feed_session: choice,
      override: override || undefined,
      posting_date: effectiveDate,
      bom_no: selectedBom || undefined,
      employee: who.operator || undefined,
      total_qty: byHeadCount ? undefined : num(systemTotal),
    });
    setMixing(false);
    if (isError(r)) {
      toast(r.error, "error");
      return;
    }
    const recipeNote =
      !usingStandingRecipe && selectedRecipe ? ` using ${selectedRecipe.item_name}` : "";
    if (r.pending) {
      toast(waitingSentence(r, program.herd_label || program.herd), "ok");
      load(program.herd, false);
      return;
    }
    toast(
      `${backdating ? `Backdated to ${effectiveDate}: ` : ""}Manufactured and issued ${fmt(r.produced_qty)} ${
        r.uom || ""
      } to ${program.herd_label || program.herd}${recipeNote} — Work Order ${r.work_order}, issued on ${
        r.issue_stock_entry
      }.`,
      "ok",
    );
    load(program.herd, false);
  }

  async function submitManual() {
    if (!program) return;
    const heads = num(manualHeads);
    // The unit goes back with each line: a dose stays a dose, and a feed
    // swapped in by weight is converted to its stock unit by the server.
    const lines = (manualRows || [])
      .map((r) => ({ item_code: r.item_code, qty: num(r.qty), uom: r.uom }))
      .filter((l) => l.qty > 0);
    if (heads <= 0) {
      toast("Enter how many animals were fed.", "error");
      return;
    }
    if (!lines.length) {
      toast("Enter a quantity for at least one ingredient.", "error");
      return;
    }
    if (!byHeadCount && num(manualTotal) <= 0) {
      toast("Enter the kilos this group was given.", "error");
      return;
    }
    setManualBusy(true);
    // The chosen recipe is the base the tune descends from — never always
    // the herd's standing ration — so a tune made from a previously-used
    // recipe stays a descendant of what the operator was actually looking
    // at, not of a ration they may have since moved away from.
    const r = await manualFeed({
      herd: program.herd,
      lines,
      heads,
      posting_date: effectiveDate,
      base_bom: selectedBom || undefined,
      employee: who.operator || undefined,
      total_qty: byHeadCount ? undefined : num(manualTotal),
    });
    setManualBusy(false);
    if (isError(r)) {
      toast(r.error, "error");
      return;
    }
    if (r.pending) {
      toast(`Manual: ${waitingSentence(r, program.herd_label || program.herd)}`, "ok");
      setManualHerd(null);
      load(program.herd, false);
      return;
    }
    toast(
      `${backdating ? `Manual, backdated to ${effectiveDate}` : "Manual"}: manufactured and issued ${fmt(
        r.produced_qty,
      )} ${r.uom || ""} — Work Order ${r.work_order}, issued on ${r.issue_stock_entry}.`,
      "ok",
    );
    // Reseed from the fresh programme (and the possibly-just-minted recipe
    // list) next time this herd is chosen.
    setManualHerd(null);
    load(program.herd, false);
  }

  // Both follow the recipe picker, not just the standing programme — see
  // runKg/runRationQty's docstrings for why the standing ration still reads
  // off the day/programme figures while a previously-used or tuned pick
  // recomputes from its own per-head amount.
  const kg = runKg(day, portion, selectedRecipe, program?.heads);
  const rationQty = runRationQty(program, portion, selectedRecipe);
  const tabs: Array<"system" | "manual" | "actuals"> = (
    [
      ["system", "system"],
      ["manual", "manual"],
      ["day_sheet", "actuals"],
    ] as Array<[FeedModeKey, "system" | "manual" | "actuals"]>
  )
    .filter(([k]) => feedTypes[k].desk)
    .map(([, tab]) => tab)
    // Mixing and issuing is the stores' and managers' (guard_stock); the day
    // sheet is whoever may record the actuals. What a user cannot do is not shown.
    .filter((tab) => (tab === "actuals" ? can.create("Livestock Feed Actual") : can.flag("stock")));
  const manualDisabled = !program ? "Select a herd first." : blocked;
  // Livestock Settings > Feed by Head Count. Off: `kg` is only a suggestion.
  const byHeadCount = day?.feed_by_head_count ?? bootstrap().feed_by_head_count;

  useEffect(() => {
    if (!byHeadCount) setSystemTotal(kg == null ? "" : String(Math.round(kg * 1000) / 1000));
  }, [byHeadCount, kg, program?.herd]);

  return (
    <Page>
      <PageHeading
        eyebrow="Upande Livestock · Feeding"
        title="Feeding"
        actions={
          // Mixing moves stock; a nutritionist-only user never reaches this
          // page, but the button stays behind the same rule as everywhere.
          // FARM-TYPE: Manufacture all (beef) does not record half/full-day
          // feeding sessions, so it sits behind the beef module switch.
          canMix() && can.module("beef") ? <ManufactureAll onDone={() => herd && load(herd, false)} /> : undefined
        }
      >
        Pick a herd. The ration scales with head count, every line is checked against the
        feed stores first, and the whole batch is issued to that herd in the same action — or
        mix every herd&rsquo;s feed for the day with Manufacture all. To change what a herd
        normally eats, use the{" "}
        <a href={routeHash("ration-editor")} className="underline underline-offset-2">
          Ration Editor
        </a>
        .
      </PageHeading>

      {/* The day this page posts against, decided before anything is filled in. */}
      <PostingDate
        backdating={backdating}
        onBackdatingChange={setBackdating}
        date={postDate}
        onDateChange={setPostDate}
        idPrefix="feed"
      />

      {/* The feed store unset: the page still shows the herd, its ration and the
          stock; this says what to set before anything can be mixed or issued. */}
      {program?.setup?.map((s) => (
        <Notice key={s} tone="info">{s}</Notice>
      ))}
      {failure && <Notice tone="error">{failure}</Notice>}

      {/* Feed milk sits beside the herd feeding: a top-level switch, because it
          picks calves, not a herd, and so needs no herd or ration to be chosen. */}
      <Tabs defaultValue="herd" className="flex flex-col gap-5">
        {/* FARM-TYPE: feeding milk (colostrum) to calves is the dairy module's. */}
        {can.flag("stock") && can.module("dairy") && (
          <TabsList className="self-start">
            <TabsTrigger value="herd">Herd feeding</TabsTrigger>
            <TabsTrigger value="milk" className="data-[state=active]:bg-sky-600 data-[state=active]:text-white">
              Feed milk
            </TabsTrigger>
          </TabsList>
        )}
        {can.module("dairy") && <TabsContent value="milk" className="mt-0">
          <Card>
            <CardHeader>
              <CardTitle>Feed milk</CardTitle>
              <CardDescription>
                Colostrum from the colostrum store, to the calves you pick. Each calf gets her own
                Feeding record, so the cost is hers.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <FeedMilk employee={who.value} blocked={blocked} date={effectiveDate} />
            </CardContent>
          </Card>
        </TabsContent>}
        <TabsContent value="herd" className="mt-0 flex flex-col gap-5">
      <Card>
        <CardHeader>
          <CardTitle>Herd</CardTitle>
          <CardDescription>
            Only herds with a ration BOM can be fed from here.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-6">
          <div className="flex w-full max-w-sm flex-col gap-1.5">
            <Label htmlFor="feed-herd" className="text-[var(--sd-muted)]">
              Herd
            </Label>
            <Select value={herd} onValueChange={chooseHerd}>
              <SelectTrigger id="feed-herd">
                <SelectValue placeholder="Select herd…" />
              </SelectTrigger>
              <SelectContent>
                {herds.map((h) => (
                  <SelectItem key={h.name} value={h.name}>
                    {h.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {loading && (
            <div className="flex items-center gap-2 text-[13px] text-[var(--sd-muted)]">
              <Loader2 className="h-4 w-4 animate-spin" />
              Checking the stores…
            </div>
          )}

          {program && (
            // One for both tabs: whichever run is made, it is this person's.
            who.mustAsk ? (
              <OperatorField operator={who.operator} onChange={who.setOperator} className="max-w-sm" />
            ) : null
          )}

          {program && typesKnown && tabs.length === 0 && (
            <Notice tone="info">
              No way of feeding is switched on for the desk. Turn one on in Settings, under
              Feeding, Feed types.
            </Notice>
          )}

          {program && tabs.length > 0 && (
            <Tabs key={tabs.join(",")} defaultValue={tabs[0]} className="flex flex-col gap-5">
              {/* One way switched on: show it without the tab list. */}
              {tabs.length > 1 && (
                <TabsList className="self-start">
                  {tabs.includes("system") && <TabsTrigger value="system">System</TabsTrigger>}
                  {tabs.includes("manual") && (
                    <TabsTrigger value="manual">Manual configuration</TabsTrigger>
                  )}
                  {tabs.includes("actuals") && <TabsTrigger value="actuals">Day sheet</TabsTrigger>}
                </TabsList>
              )}

              {tabs.includes("system") && <TabsContent value="system" className="flex flex-col gap-5">
                <RecipePicker
                  recipes={recipes}
                  value={selectedBom}
                  onChange={chooseRecipe}
                  idPrefix="feed-system"
                />

                <FigureRow>
                  <Figure label="Head count" value={String(program.heads)} />
                  <Figure
                    label="Per head"
                    value={fmt(program.per_head_qty)}
                    unit={program.uom}
                  />
                  <Figure
                    label="To manufacture"
                    value={fmt(program.total_manufacture_qty)}
                    unit={program.uom}
                  />
                  <Figure
                    label={`${program.production_item_name} in store`}
                    value={fmt(program.available_in_store)}
                    unit={program.uom}
                  />
                </FigureRow>

                {/* Derived from the stores actually chosen, like the rows
                    below. `program.shortages` answers for the engine's own
                    choice and would contradict the table as soon as an
                    operator picked a different store. */}
                {shortLines(program.lines, lineStore).length === 0 ? (
                  <Pill tone="ok">
                    Enough stock to manufacture {program.production_item_name}
                  </Pill>
                ) : (
                  <Pill tone="short">
                    Short:{" "}
                    {shortLines(program.lines, lineStore)
                      .map((l) => l.item_name)
                      .join(", ")}
                  </Pill>
                )}

                <RequirementTable
                  lines={program.lines}
                  showConcentrateTag
                  stores={program.warehouses}
                  plans={plans}
                  lineStore={lineStore}
                  lineBatch={lineBatch}
                  onStore={(item, w) => setLineStore((s) => ({ ...s, [item]: w }))}
                  onBatch={(item, b) => setLineBatch((s) => ({ ...s, [item]: b }))}
                />

                <div className="flex min-w-[240px] max-w-[420px] flex-col gap-1.5">
                  <Label htmlFor="f-from">Take feed from</Label>
                  <Picker
                    id="f-from"
                    value={fromStore}
                    onChange={setFromStore}
                    options={[
                      { value: "", label: "Any feed store (in the usual order)" },
                      ...(program.warehouses || []).map((w) => ({ value: w, label: w })),
                    ]}
                    label="Source store"
                    placeholder="Any feed store"
                  />
                </div>

                <p className="text-[12px] text-[var(--sd-quiet)]">
                  Left on "any", stock is checked in the order set on Livestock Settings →
                  Feed Source Warehouses, and a line is sourced from the first store that
                  can cover it in full. Naming a store draws every line from that one, and
                  the batch is picked from what that store holds. What each concentrate
                  would take to mix is on the Concentrate page.
                  {!usingStandingRecipe && (
                    <>
                      {" "}
                      The figures above are the standing ration's — this run will mix the
                      recipe selected above instead, and the store is still checked when it
                      posts.
                    </>
                  )}
                </p>

                {secondSessionDue(day?.session) && (
                  <Notice tone="info">
                    Second session due: {program.herd_label || program.herd} was fed half a day.
                    Feed the other half ({choiceLabel("Half", day?.session).toLowerCase()}).
                  </Notice>
                )}
                <DayStatus day={day} />

                <div className="flex flex-col gap-4 rounded-[var(--sd-radius-lg)] border border-[var(--sd-line)] px-4 py-4">
                  <div className="flex flex-wrap items-end justify-between gap-5">
                    <div className="flex w-full max-w-xs flex-col gap-2">
                      <Label className="text-[var(--sd-muted)]">This run</Label>
                      <SessionControl
                        value={portion === 1 ? "Full" : "Half"}
                        onChange={(c) => setPortion(c === "Full" ? 1 : 0.5)}
                        state={day?.session}
                        disabled={mixing}
                        allowed={allowedNow}
                      />
                      <StateChip session={day?.session} />
                    </div>
                    {!byHeadCount && (
                      <div className="flex flex-col gap-1.5">
                        <Label htmlFor="f-total" className="text-[var(--sd-muted)]">
                          Total fed (kg)
                        </Label>
                        <Input
                          id="f-total"
                          type="number"
                          min={0}
                          step="any"
                          className="w-36 text-right tabular-nums"
                          value={systemTotal}
                          onChange={(e) => setSystemTotal(e.target.value)}
                        />
                        <span className="text-[11px] text-[var(--sd-quiet)]">
                          Suggested {kg == null ? "—" : fmt(kg)} kg: head count &times; per head. What
                          you type is what is mixed.
                        </span>
                      </div>
                    )}
                    <div className="flex flex-col gap-1">
                      <span className="text-[10px] font-medium uppercase tracking-[0.14em] text-[var(--sd-quiet)]">
                        Goes in the trough
                      </span>
                      <span className="text-[26px] font-semibold leading-none tracking-[-0.02em] text-[var(--sd-ink)] tabular-nums">
                        {byHeadCount ? (kg == null ? "—" : fmt(kg)) : fmt(num(systemTotal))}
                        <span className="ml-1 text-[13px] font-medium text-[var(--sd-muted)]">
                          kg
                        </span>
                      </span>
                      {byHeadCount && rationQty != null && (
                        <span className="text-[11px] text-[var(--sd-quiet)]">
                          {fmt(rationQty)}{" "}
                          {selectedRecipe && !selectedRecipe.is_standing
                            ? selectedRecipe.uom
                            : program.uom}{" "}
                          of {program.production_item_name}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-3">
                    {allowedNow.length > 0 && <Button
                      onClick={mixAndFeed}
                      // Short TODAY still records the feeding — its stock
                      // waits as a draft. Only a backdated run must be covered:
                      // a draft dated last month would be a different run.
                      disabled={mixing || !!blocked || (backdating && usingStandingRecipe && !program.can_manufacture)}
                    >
                      {mixing ? "Mixing…" : "Mix & feed"}
                    </Button>}
                    {backdating && <Mark>Backdated · {effectiveDate}</Mark>}
                    {usingStandingRecipe && !program.can_manufacture && (
                      <span className="text-[12px] text-[var(--sd-quiet)]">
                        {backdating
                          ? "A short line has to be covered before a backdated run can post."
                          : "Short: the feeding is still recorded, and its stock waits as a draft on Transactions until the feed is in."}
                      </span>
                    )}
                  </div>
                </div>
              </TabsContent>}

              {tabs.includes("manual") && <TabsContent value="manual" className="flex flex-col gap-5">
                <RecipePicker
                  recipes={recipes}
                  value={selectedBom}
                  onChange={chooseRecipe}
                  idPrefix="feed-manual"
                />
                <ManualConfig
                  rows={manualHerd === program.herd ? manualRows : null}
                  onRowsChange={setManualRows}
                  heads={manualHeads}
                  onHeadsChange={setManualHeads}
                  date={shownDate}
                  onSubmit={submitManual}
                  busy={manualBusy}
                  disabledReason={manualDisabled}
                  byHeadCount={byHeadCount}
                  total={manualTotal}
                  onTotalChange={setManualTotal}
                />
              </TabsContent>}

              {tabs.includes("actuals") && <TabsContent value="actuals" className="flex flex-col gap-5">
                <FeedDay employee={who.value} blocked={blocked} />
              </TabsContent>}
            </Tabs>
          )}
        </CardContent>
      </Card>
        </TabsContent>
      </Tabs>
    </Page>
  );
}
