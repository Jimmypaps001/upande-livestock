import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowRight, Baby, Plus, X } from "lucide-react";
import { DatePicker } from "@/components/DatePicker";
import { EventDate } from "@/components/EventDate";
import { Notice } from "@/components/feeding/Notice";
import { Page, PageHeading } from "@/components/PageShell";
import { RefreshButton } from "@/components/RefreshButton";
import { Button } from "@/components/ui/button";
import {
  Card, CardContent, CardDescription, CardHeaderRow, CardHeading, CardTitle, CardTools,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Picker } from "@/components/ui/picker";
import { Textarea } from "@/components/ui/textarea";
import { useToast } from "@/components/Toast";
import { useSaveShortcut } from "@/lib/use-save-shortcut";
import { isError } from "@/lib/frappe";
import {
  getBreedingOptions,
  getCalvingDestinations,
  getMovementOptions,
  recordBirth,
  suggestBookNumber,
  type AnimalChoice,
  type BreedingOptions,
  type CalvingDestinations,
  type MovementOptions,
} from "@/lib/events";
import { OperatorField } from "@/components/events/OperatorField";
import { RetroBirth } from "@/components/events/RetroBirth";
import { BackdatedBadge } from "@/components/BackdatedBadge";
import {
  birthCheck,
  blankRetro,
  needsService,
  retroPayload,
  retroProblems,
  type BirthCheck,
  type RetroForm,
} from "@/lib/birth-window";
import { usePostingDay } from "@/lib/posting-day";
import { StockPicker, blankRow, type ItemRow } from "@/components/stock/StockPicker";
import { useBatchPlans } from "@/lib/use-batch-plans";
import { useOperator } from "@/lib/operator";
import { cn, todayISO } from "@/lib/utils";
import { useFixFor, withFixChoice } from "@/lib/needs-backdating";

interface CalfRow {
  key: number;
  sex: "Female" | "Male";
  burn_name: string;
  birth_weight: string;
  /** "" means the herd Settings routes this calf's sex to. */
  herd: string;
  is_stillborn: boolean;
  /** The book number: suggested by the server until the person types one. */
  book_number: string;
  book_touched: boolean;
}

let nextKey = 1;
const blankCalf = (): CalfRow => ({
  key: nextKey++,
  sex: "Female",
  burn_name: "",
  birth_weight: "",
  herd: "",
  is_stillborn: false,
  book_number: "",
  book_touched: false,
});

/**
 * A calving: the cow, the calves, and where all of them end up.
 *
 * THREE ANIMALS CHANGE HERD AT A CALVING and until recently two of them did —
 * the calves were routed by sex and the cow stayed in the dry herd she calved
 * in, because nothing moved her. So the destinations are shown BEFORE anything
 * is written, while the person at the pen can still say it is wrong.
 *
 * THE BOOK NUMBER IS SUGGESTED, NOT ASKED FOR. The box is filled with the
 * farm's next register entry — A057/26 for a heifer, B014/26 for a bull,
 * twins consecutive — and flips A/B when the sex changes. It can be edited;
 * the server refuses a number already held and says which animal holds it.
 */
export function Calving() {
  const [options, setOptions] = useState<MovementOptions | null>(null);
  const [loading, setLoading] = useState(true);
  const [failure, setFailure] = useState<string | null>(null);
  const [dam, setDam] = useState<string | null>(null);
  const [when, setWhen] = useState(todayISO());
  const [remarks, setRemarks] = useState("");
  const [calves, setCalves] = useState<CalfRow[]>([blankCalf()]);
  const [where, setWhere] = useState<CalvingDestinations | null>(null);
  const [itemRows, setItemRows] = useState<ItemRow[]>(() => [blankRow()]);
  const plans = useBatchPlans(itemRows);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const [term, setTerm] = useState("");
  const who = useOperator(options?.employee);
  const [bookHints, setBookHints] = useState<Record<number, { ok: boolean; text: string }>>({});
  // A "needs backdating" link (lib/needs-backdating): a heifer standing in a
  // milking herd with no calving on file. She is picked — offered even when
  // she is outside the calving window — and the date opens back to her move.
  const fix = useFixFor("Calving");
  const [fixDone, setFixDone] = useState<string | null>(null);
  useEffect(() => {
    if (!options || !fix.active || !fix.animal || fixDone === fix.animal) return;
    setFixDone(fix.animal);
    setDam(fix.animal);
    if (fix.on) setWhen(fix.on);
  }, [options, fix.active, fix.animal, fix.on, fixDone]);
  const dateBack = fix.active && dam === fix.animal;

  // Fill every calf's number that nobody has typed over. Asked per sex, once
  // for the whole group, so twins come out consecutive.
  const suggestKey =
    when + "|" + calves.map((c) => `${c.key}:${c.sex}:${c.is_stillborn ? 1 : 0}:${c.book_touched ? 1 : 0}`).join("|");
  useEffect(() => {
    let live = true;
    void (async () => {
      for (const sex of ["Female", "Male"] as const) {
        const group = calves.filter((c) => c.sex === sex && !c.is_stillborn);
        if (!group.length) continue;
        const r = await suggestBookNumber({ sex, birth_date: when, count: group.length });
        if (!live || isError(r)) continue;
        setCalves((s) => {
          let k = 0;
          return s.map((c) => {
            if (c.sex !== sex || c.is_stillborn || c.book_touched) return c;
            const id = r.ids?.[k++] ?? "";
            return id === c.book_number ? c : { ...c, book_number: id };
          });
        });
      }
    })();
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [suggestKey]);

  // The live uniqueness hint, for numbers somebody typed.
  const checkKey = calves
    .map((c) => (c.book_touched && !c.is_stillborn ? `${c.key}:${c.sex}:${c.book_number}` : ""))
    .join("|") + when;
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      calves.forEach((c) => {
        if (!c.book_touched || c.is_stillborn || !c.book_number.trim()) {
          setBookHints((h) => (c.key in h ? (({ [c.key]: _drop, ...rest }) => rest)(h) : h));
          return;
        }
        void suggestBookNumber({ sex: c.sex, birth_date: when, check: c.book_number }).then((r) => {
          if (!live || isError(r) || !r.check) return;
          setBookHints((h) => ({
            ...h,
            [c.key]: r.check!.ok
              ? { ok: true, text: `${r.check!.id} is free.` }
              : { ok: false, text: r.check!.error || "That number cannot be used." },
          }));
        });
      });
    }, 350);
    return () => {
      live = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [checkKey]);
  // THE BIRTH WINDOW (lib/birth-window). Asked the moment a cow and a day are
  // picked: may this birth be recorded as it stands, and if not, the retro path.
  const day = usePostingDay();
  const birthDate = when || day?.today || todayISO();
  const [check, setCheck] = useState<BirthCheck | null>(null);
  const [retro, setRetro] = useState<RetroForm>(blankRetro);
  const [breeding, setBreeding] = useState<BreedingOptions | null>(null);
  const needRetro = !!check && check.allowed === false;

  useEffect(() => {
    let live = true;
    setCheck(null);
    setRetro(blankRetro());
    if (!dam) return;
    void birthCheck({ dam, birth_date: birthDate }).then((r) => {
      if (live && !isError(r)) setCheck(r);
    });
    return () => {
      live = false;
    };
  }, [dam, birthDate]);

  // The service form needs the breeding screen's choices; only fetched when the
  // retro path is actually shown.
  useEffect(() => {
    if (!needRetro || breeding) return;
    void getBreedingOptions().then((r) => {
      if (!isError(r)) setBreeding(r);
    });
  }, [needRetro, breeding]);

  // A service date picked: where her history puts her that day starts the herd
  // picker, unless somebody has already chosen one.
  const serviceDate = retro.service_date;
  useEffect(() => {
    let live = true;
    if (!dam || !needRetro || !serviceDate) return;
    void birthCheck({ dam, birth_date: birthDate, service_date: serviceDate }).then((r) => {
      if (!live || isError(r)) return;
      setCheck((c) => (c ? { ...c, herd_on_service_date: r.herd_on_service_date } : c));
      if (r.herd_on_service_date) setRetro((f) => (f.herd ? f : { ...f, herd: r.herd_on_service_date || "" }));
    });
    return () => {
      live = false;
    };
  }, [dam, birthDate, needRetro, serviceDate]);

  const problems = needRetro && check ? retroProblems(retro, birthDate, check) : [];
  const blocked = needRetro && (!check?.retro_allowed || problems.length > 0);

  const load = useCallback(async () => {
    setLoading(true);
    const r = await getMovementOptions();
    setLoading(false);
    if (isError(r)) {
      setFailure(r.error);
      return;
    }
    setFailure(null);
    setOptions(r);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Asked the moment a cow is picked, because it is a question and not the
  // first half of the answer — nothing is written by asking.
  useEffect(() => {
    let live = true;
    if (!dam) {
      setWhere(null);
      return;
    }
    void getCalvingDestinations(dam).then((r) => {
      if (live) setWhere(isError(r) ? null : r);
    });
    return () => {
      live = false;
    };
  }, [dam]);

  // WHO MAY CALVE IS NOT EVERYONE. In calf, dried off, and near her date —
  // worked out on the server from the farm's own gestation length and calving
  // lead, so the window moves when Settings moves. A calving creates an animal
  // and retires a pregnancy, which is far too much to hang on picking the wrong
  // cow out of four hundred.
  //
  // The list is never empty of a cow who is genuinely calving: it is ordered by
  // how close she is, overdue first, and a cow outside the window still appears
  // — marked — because calves arrive early and a screen that refused to record
  // one would send the herdsman to the desk to do it anyway.
  const animals = withFixChoice(options?.calving_animals ?? [], fix.choice);
  const chosen = animals.find((a) => a.name === dam) || null;
  const results = useMemo(() => {
    const q = term.trim().toLowerCase();
    if (!q) return animals;
    return animals.filter((a) =>
      [a.name, a.label, a.herd_label || ""].some((f) => f.toLowerCase().includes(q)),
    );
  }, [animals, term]);

  useSaveShortcut(() => void send(), !!dam && !busy && !who.needed && !blocked);

  async function send() {
    if (!dam) return;
    if (blocked) {
      toast(check?.retro_allowed === false ? check.retro_refusal : problems.join(" "), "error");
      return;
    }
    setBusy(true);
    const r = await recordBirth({
      dam,
      retro: needRetro && check ? retroPayload(retro, check) : undefined,
      event_date: when,
      remarks: remarks.trim() || undefined,
      operator: who.value,
      // Never an empty batch_no: an empty string reads as a batch named "".
      items: itemRows
        .filter((r) => r.item && Number(r.qty) > 0)
        .map((r) => ({
          item_code: r.item,
          qty: Number(r.qty),
          source_warehouse: r.store,
          batch_no: r.batch || undefined,
        })),
      outcome: calves.every((c) => c.is_stillborn) ? "Still Birth" : "Live Birth",
      calves: calves.map((c) => ({
        sex: c.sex,
        book_number: c.is_stillborn ? undefined : c.book_number.trim() || undefined,
        burn_name: c.burn_name.trim() || undefined,
        birth_weight: c.birth_weight ? Number(c.birth_weight) : undefined,
        herd: c.herd || undefined,
        is_stillborn: c.is_stillborn,
      })),
    });
    setBusy(false);
    if (isError(r)) {
      // "Record the service first": the screen opens the retro path rather
      // than leaving the refusal as words only.
      if (needsService(r)) setCheck({ ...(r as unknown as BirthCheck), allowed: false });
      toast(r.error, "error");
      return;
    }
    const back = r.retro
      ? ` Back-recorded (backdated): service ${r.retro.service}${
          r.retro.pregnancy_diagnosis ? `, diagnosis ${r.retro.pregnancy_diagnosis}` : ""
        }${r.retro.movements?.length ? `, ${r.retro.movements.length} herd move(s)` : ""}.`
      : "";
    const born = (r.calves || []).map((c) => c.animal).filter(Boolean);
    if (dateBack) fix.clear();
    const warned = (r.warnings ?? []).filter(Boolean);
    if (warned.length) toast(warned.join(" "), "warn");
    toast(
      born.length
        ? `${dam} calved — ${born.join(", ")} ${born.length === 1 ? "is" : "are"} on the farm, numbered in order.${back}`
        : `${dam} calved — ${r.name}.${back}`,
    );
    setDam(null);
    setCalves([blankCalf()]);
    setRemarks("");
    setItemRows([blankRow()]);
    void load();
  }

  return (
    <Page>
      <PageHeading eyebrow="Upande Livestock · Breeding" title="Calving">
        The cow, the calves, and where each of them stands afterwards. The book
        number is suggested from the farm's register; change it if the paper says otherwise.
      </PageHeading>

      {failure && <Notice tone="error">{failure}</Notice>}

      <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,320px)_minmax(0,1fr)]">
        <Card>
          <CardHeaderRow>
            <CardHeading>
              <CardTitle>Which cow calved</CardTitle>
              <CardDescription>Any animal on the farm.</CardDescription>
            </CardHeading>
            <CardTools>
              <RefreshButton onClick={load} loading={loading} label="the list" />
            </CardTools>
          </CardHeaderRow>
          <CardContent className="flex flex-col gap-3 pt-0">
            <Input
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              placeholder="Number, name or herd…"
              aria-label="Find the cow that calved"
              className="h-10 rounded-[var(--sd-radius-pill)] border-[var(--sd-line)] bg-[var(--sd-bg-soft)] text-[13px]"
            />
            <ul className="flex max-h-[420px] flex-col gap-1 overflow-y-auto">
              {results.map((a: AnimalChoice) => (
                <li key={a.name}>
                  <button
                    type="button"
                    onClick={() => setDam(a.name)}
                    className={cn(
                      "flex w-full flex-col rounded-[var(--sd-radius-lg)] px-3 py-2.5 text-left transition-all",
                      a.name === dam ? "bg-[var(--sd-bg-soft)]" : "hover:bg-[var(--sd-bg-soft)]",
                    )}
                  >
                    <span className="truncate text-[13px] font-medium text-[var(--sd-ink)]">
                      {a.label}
                    </span>
                    <span className="truncate text-[11.5px] text-[var(--sd-muted)]">
                      {a.herd_label || a.herd || "no herd"}
                      {a.days_to_calving != null && (
                        <span
                          className={cn(
                            "ml-2",
                            a.days_to_calving < 0 ? "text-[var(--sd-sev-critical)]" : "",
                          )}
                        >
                          {a.days_to_calving < 0
                            ? `${-a.days_to_calving} days overdue`
                            : `due in ${a.days_to_calving} days`}
                        </span>
                      )}
                      {a.dried_off === false && (
                        <span className="ml-2 text-[var(--sd-sev-moderate)]">not dried off</span>
                      )}
                    </span>
                  </button>
                </li>
              ))}
              {!results.length && (
                <li className="rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] px-3 py-6 text-center text-[12.5px] text-[var(--sd-muted)]">
                  {term
                    ? `Nobody matches “${term}”.`
                    : "No cow is near calving. A calving is recorded against a confirmed pregnancy, so there is nothing to record against yet."}
                </li>
              )}
            </ul>
          </CardContent>
        </Card>

        <div className="flex min-w-0 flex-col gap-5">
          {where && chosen && (
            <Card>
              <CardHeaderRow>
                <CardHeading>
                  <CardTitle>Where everyone ends up</CardTitle>
                  <CardDescription>
                    Shown before anything is written, while it can still be called wrong.
                  </CardDescription>
                </CardHeading>
              </CardHeaderRow>
              <CardContent className="flex flex-col gap-2 pt-0">
                <Destination label={chosen.label} from={where.dam.from_herd} to={where.dam.to_herd}
                             moving={where.dam.will_move} reason={where.dam.reason} />
                <Destination label="A heifer calf" to={where.female_calf.to_herd} moving
                             reason={where.female_calf.reason} />
                <Destination label="A bull calf" to={where.male_calf.to_herd} moving
                             reason={where.male_calf.reason} />
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeaderRow>
              <CardHeading>
                <CardTitle>{chosen ? `${chosen.label} calved` : "Nothing selected"}</CardTitle>
                <CardDescription>
                  {chosen ? "One row per calf, twins included." : "Pick a cow on the left."}
                </CardDescription>
              </CardHeading>
            </CardHeaderRow>
            <CardContent className="flex flex-col gap-4 pt-0">
              {!chosen ? (
                <p className="text-[13px] text-[var(--sd-muted)]">
                  A calving creates animals, so it asks for each one.
                </p>
              ) : (
                <>
                  {dateBack && fix.row && (
                    <Notice tone="info">
                      Backdating for {fix.row.label}: {fix.row.missing.toLowerCase()} — in {fix.row.herd}
                      {fix.row.since ? ` since ${fix.row.since}` : ""}. Date the calving to when it happened.
                    </Notice>
                  )}
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="flex flex-col gap-1.5">
                      <Label htmlFor="c-when">Calved on</Label>
                      <EventDate id="c-when" value={when} onChange={setWhen} allowPast={dateBack} />
                    </div>
                  </div>

                  {check?.allowed && check.basis && (
                    <p className="text-[12.5px] text-[var(--sd-muted)]" data-testid="birth-basis">
                      {check.basis.kind === "diagnosis"
                        ? `Recorded against her confirmed pregnancy (service ${check.basis.service}, ${check.basis.service_date}).`
                        : `Recorded against her service on ${check.basis.service_date} (${check.basis.service}), which fits the ${check.window.min_days}–${check.window.max_days} day window.`}
                    </p>
                  )}
                  {when && day && when < day.today && (
                    <div className="flex items-center gap-2 text-[12px] text-[var(--sd-muted)]">
                      <BackdatedBadge /> This calving is dated before today and will be marked backdated.
                    </div>
                  )}
                  {/* FARM-TYPE: where the birth window is not enforced (dairy), a birth
                      with no service in the window is allowed; say so, do not block. */}
                  {check && check.allowed !== false && !check.basis && check.message && (
                    <Notice tone="info">{check.message}</Notice>
                  )}
                  {needRetro && check && (
                    <RetroBirth
                      dam={chosen.label}
                      birthDate={birthDate}
                      check={check}
                      form={retro}
                      onChange={setRetro}
                      serviceTypes={breeding?.service_types ?? []}
                      sires={breeding?.sires ?? []}
                      straws={breeding?.items_by_event?.["Service"] ?? breeding?.semen_items ?? []}
                      herds={options?.herds ?? []}
                    />
                  )}

                  <div className="flex flex-col gap-2">
                    <Label>The calves</Label>
                    {calves.map((c, i) => (
                      <div
                        key={c.key}
                        className="flex flex-wrap items-end gap-3 rounded-[var(--sd-radius-lg)] bg-[var(--sd-bg-soft)] px-3.5 py-3 shadow-[var(--sd-shadow-inset)]"
                      >
                        <div className="flex flex-col gap-1.5">
                          <Label htmlFor={`c-sex-${c.key}`}>Sex</Label>
                          <Picker
                            id={`c-sex-${c.key}`}
                            value={c.sex}
                            onChange={(next) =>
                              setCalves((s) =>
                                s.map((x, j) =>
                                  j === i ? { ...x, sex: next as "Female" | "Male", book_touched: false } : x,
                                ),
                              )
                            }
                            options={["Female", "Male"]}
                            label={`Calf ${i + 1} sex`}
                            className="w-[130px]"
                          />
                        </div>
                        <div className="flex flex-col gap-1.5">
                          <Label htmlFor={`c-book-${c.key}`}>Book no.</Label>
                          <Input
                            id={`c-book-${c.key}`}
                            data-testid={`c-book-${i}`}
                            value={c.is_stillborn ? "" : c.book_number}
                            disabled={c.is_stillborn}
                            placeholder={c.is_stillborn ? "None - stillborn" : "Suggested"}
                            onChange={(e) =>
                              setCalves((s) =>
                                s.map((x, j) =>
                                  j === i ? { ...x, book_number: e.target.value.toUpperCase(), book_touched: true } : x,
                                ),
                              )
                            }
                            className="w-40"
                          />
                          {bookHints[c.key] && !c.is_stillborn && (
                            <span
                              data-testid={`c-book-hint-${i}`}
                              className={cn(
                                "max-w-[220px] text-[11.5px]",
                                bookHints[c.key].ok ? "text-[var(--sd-muted)]" : "text-[var(--sd-sev-critical)]",
                              )}
                            >
                              {bookHints[c.key].text}
                            </span>
                          )}
                        </div>
                        <div className="flex flex-col gap-1.5">
                          <Label htmlFor={`c-name-${c.key}`}>Name</Label>
                          <Input
                            id={`c-name-${c.key}`}
                            value={c.burn_name}
                            onChange={(e) =>
                              setCalves((s) =>
                                s.map((x, j) => (j === i ? { ...x, burn_name: e.target.value } : x)),
                              )
                            }
                            className="w-40"
                          />
                        </div>
                        <div className="flex flex-col gap-1.5">
                          <Label htmlFor={`c-wt-${c.key}`}>Birth weight (kg)</Label>
                          <Input
                            id={`c-wt-${c.key}`}
                            type="number"
                            min={0}
                            step="0.1"
                            value={c.birth_weight}
                            onChange={(e) =>
                              setCalves((s) =>
                                s.map((x, j) => (j === i ? { ...x, birth_weight: e.target.value } : x)),
                              )
                            }
                            className="w-32"
                          />
                        </div>
                        <div className="flex flex-col gap-1.5">
                          <Label htmlFor={`c-herd-${c.key}`}>Herd</Label>
                          <Picker
                            id={`c-herd-${c.key}`}
                            value={c.herd}
                            onChange={(next) =>
                              setCalves((s) => s.map((x, j) => (j === i ? { ...x, herd: next } : x)))
                            }
                            options={(options?.herds ?? []).map((h) => ({ value: h.name, label: h.label }))}
                            clearable
                            clearLabel={`Default — ${
                              (c.sex === "Female" ? where?.female_calf.to_herd : where?.male_calf.to_herd) ||
                              "from Settings"
                            }`}
                            label={`Calf ${i + 1} herd`}
                            className="w-[190px]"
                          />
                        </div>
                        <label className="flex items-center gap-2 pb-2 text-[12.5px] text-[var(--sd-muted)]">
                          <input
                            type="checkbox"
                            checked={c.is_stillborn}
                            onChange={(e) =>
                              setCalves((s) =>
                                s.map((x, j) =>
                                  j === i ? { ...x, is_stillborn: e.target.checked } : x,
                                ),
                              )
                            }
                          />
                          Stillborn
                        </label>
                        {calves.length > 1 && (
                          <button
                            type="button"
                            onClick={() => setCalves((s) => s.filter((_, j) => j !== i))}
                            aria-label={`Remove calf ${i + 1}`}
                            className="mb-2 text-[var(--sd-quiet)] transition-colors hover:text-[var(--sd-sev-critical)]"
                          >
                            <X className="h-4 w-4" />
                          </button>
                        )}
                      </div>
                    ))}
                    <button
                      type="button"
                      onClick={() => setCalves((s) => [...s, blankCalf()])}
                      className="inline-flex w-fit items-center gap-1.5 text-[12.5px] font-medium text-[var(--sd-muted)] transition-colors hover:text-[var(--sd-ink)]"
                    >
                      <Plus className="h-3.5 w-3.5" strokeWidth={2.5} />
                      Another calf
                    </button>
                  </div>

                  {/* `undefined` while the options have not named a list: nothing
                      is shown, because "nothing is mapped" is only for an
                      explicit empty one. */}
                  <StockPicker
                    choices={options?.items_by_event?.["Calving"]}
                    rows={itemRows}
                    onChange={setItemRows}
                    plans={plans}
                  />

                  <div className="flex flex-col gap-1.5">
                    <Label htmlFor="c-remarks">Notes</Label>
                    <Textarea
                      id="c-remarks"
                      value={remarks}
                      onChange={(e) => setRemarks(e.target.value)}
                      placeholder="Assisted; cow and calf up within the hour."
                    />
                  </div>

                  {who.mustAsk && (
                    <OperatorField operator={who.operator} onChange={who.setOperator} />
                  )}
                  {needRetro && check?.retro_allowed && problems.length > 0 && (
                    <ul className="list-disc pl-5 text-[12px] text-[var(--sd-muted)]" data-testid="retro-problems">
                      {problems.map((p) => <li key={p}>{p}</li>)}
                    </ul>
                  )}
                  <Button onClick={send} disabled={busy || who.needed || blocked}>
                    <Baby className="mr-2 h-4 w-4" strokeWidth={1.75} />
                    {busy
                      ? "Recording…"
                      : needRetro
                        ? `Back-record the service and record the calving (${calves.length} calf${calves.length === 1 ? "" : "s"})`
                        : `Record the calving (${calves.length} calf${calves.length === 1 ? "" : "s"})`}
                  </Button>
                </>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </Page>
  );
}

function Destination({
  label,
  from,
  to,
  moving,
  reason,
}: {
  label: string;
  from?: string;
  to: string;
  moving: boolean;
  reason: string;
}) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 px-1 py-1.5 text-[12.5px]">
      <span className="font-medium text-[var(--sd-ink)]">{label}</span>
      {from && <span className="text-[var(--sd-muted)]">{from}</span>}
      <ArrowRight className="h-3.5 w-3.5 shrink-0 text-[var(--sd-quiet)]" strokeWidth={2} />
      <span className={cn(moving ? "font-medium text-[var(--sd-ink)]" : "text-[var(--sd-muted)]")}>
        {to}
      </span>
      <span className="text-[11.5px] text-[var(--sd-quiet)]">— {reason}</span>
    </div>
  );
}
