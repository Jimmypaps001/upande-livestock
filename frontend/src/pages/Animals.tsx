import { CullTrailCard } from "@/components/culling/CullTrailCard";
import { useCallback, useEffect, useRef, useState } from "react";
import { BarChart3, CalendarClock, ChevronLeft, ShieldAlert } from "lucide-react";
import { AnimalFinances, AnimalMilkChart } from "@/components/animals/AnimalFinances";
import { can } from "@/lib/can";
import { CompareDialog } from "@/components/animals/CompareDialog";
import { PhotoGallery } from "@/components/animals/PhotoGallery";
import { PhotoStrip } from "@/components/animals/PhotoStrip";
import { AnimalPortrait, AnimalPortraitSkeleton } from "@/components/animals/AnimalPortrait";
import { AnimalSearch } from "@/components/animals/AnimalSearch";
import { CycleRing, CycleRingSkeleton } from "@/components/animals/CycleRing";
import { BullPanel } from "@/components/animals/BullPanel";
import { FamilyCard } from "@/components/animals/FamilyCard";
import { BullStatus, GrowthLadder } from "@/components/animals/MaleCycle";
import { EventFeed, EventFeedSkeleton } from "@/components/animals/EventFeed";
import { KpiRadar, KpiRadarSkeleton } from "@/components/animals/KpiRadar";
import { LifeTimeline, LifeTimelineSkeleton } from "@/components/animals/LifeTimeline";
import { Figure, FigureRow } from "@/components/Figure";
import { Notice } from "@/components/feeding/Notice";
import { AnimalBackdateNotice, BackdateNeededBanner } from "@/components/BackdateNeeded";
import { Page, PageHeading } from "@/components/PageShell";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeaderRow,
  CardHeading,
  CardTitle,
} from "@/components/ui/card";
import {
  benchmarkAxes,
  getAnimalProfile,
  getAnimals,
  getHerdBenchmarks,
  markCullReview,
  type HerdBenchmarks,
} from "@/lib/animals-api";
import { isError } from "@/lib/frappe";
import { getBullEconomicsBulk, type BullEconomics } from "@/lib/bulls";
import { ageFrom, cycleKind, pronouns, type AnimalProfile, type AnimalSummary } from "@/lib/animals";
import { Button } from "@/components/ui/button";

/**
 * One animal, whole.
 *
 * The farm knows a cow by her number and by her story — five calvings, one
 * abortion, the mastitis in the spring — and that story is spread across four
 * doctypes and a dozen screens. This page is the one place it is assembled.
 *
 * The shape is a search beside a record: the list never goes away, because
 * looking one cow up almost always means looking the next one up straight
 * after, and a page that made you navigate back to search would charge for
 * that every time.
 *
 * The right rail is who she is — her photograph, and the six-axis shape of how
 * she has performed. The middle is what has happened to her. The division is
 * deliberate: identity does not scroll, history does.
 *
 * TWO CALLS, NOT ONE. The search list is redrawn as somebody types; the profile
 * walks an animal's whole event history. Asking for both together would make
 * the page as slow as its slowest cow. Profiles are cached as they arrive, so
 * looking one cow up and then comparing her with two others is three trips,
 * not three every time the dialog re-renders.
 */
export function Animals() {
  const [herd, setHerd] = useState<AnimalSummary[]>([]);
  const [selected, setSelected] = useState<AnimalSummary | null>(null);
  const [profiles, setProfiles] = useState<Record<string, AnimalProfile>>({});
  const [comparing, setComparing] = useState(false);
  const [bench, setBench] = useState<HerdBenchmarks | null>(null);
  const [culled, setCulled] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [bulls, setBulls] = useState<Record<string, BullEconomics>>({});
  const bullsAsked = useRef(false);
  const herdRef = useRef<AnimalSummary[]>([]);
  herdRef.current = herd;

  // A bull is asked about once for the whole list, and only when a bull is on
  // screen: the figures walk every herd's feed days, which a cow's page never needs.
  const loadBulls = useCallback(() => {
    // FARM-TYPE: a bull calf's feed against his sale value is the dairy module's (bull purpose).
    if (bullsAsked.current || !herdRef.current.length || !can.module("dairy")) return;
    bullsAsked.current = true;
    void getBullEconomicsGuarded();
  }, [herd.length]);
  async function getBullEconomicsGuarded() {
    const r = await getBullEconomicsBulk(
      herdRef.current.filter((a) => a.sex === "Male").map((a) => a.id),
    );
    if (isError(r)) bullsAsked.current = false;
    else setBulls(r.bulls);
  }

  const profile = selected ? profiles[selected.id] ?? null : null;
  // A bull has no calving loop. The list already knows his sex, so the page
  // takes the bull's shape before his profile has arrived.
  const bull = (profile?.sex ?? selected?.sex) === "Male";
  // The cycle the server chose for the animal: a female runs the calving loop;
  // a male on feed a weight ladder; a breeding bull has a status.
  const kind = profile ? cycleKind(profile.cycle) : "repro";
  const male = kind === "growth" || kind === "bull" || kind === "retired" && profile?.sex === "Male";
  const growth = profile?.cycle.growth ?? null;
  const showBeef = can.module("beef");
  const showDairy = can.module("dairy");

  const fetchProfile = useCallback((id: string) => {
    setProfiles((have) => {
      if (have[id]) return have;
      void getAnimalProfile(id).then((r) => {
        if (!isError(r)) setProfiles((s) => ({ ...s, [id]: r }));
      });
      return have;
    });
  }, []);

  const reloadProfile = useCallback((id: string) => {
    void getAnimalProfile(id).then((r) => {
      if (!isError(r)) setProfiles((s) => ({ ...s, [id]: r }));
    });
  }, []);

  useEffect(() => {
    void getAnimals().then((r) => {
      if (isError(r)) {
        setFailure(r.error);
        return;
      }
      setHerd(r.animals);
      setSelected((current) => current ?? r.animals[0] ?? null);
    });
  }, []);

  useEffect(() => {
    if (selected) fetchProfile(selected.id);
    if (selected?.sex === "Male") loadBulls();
  }, [selected, fetchProfile, loadBulls]);

  // The herd's own medians, which are real even while the profiles are not:
  // the comparison is the one thing on this page that would be a lie if it
  // used made-up averages.
  useEffect(() => {
    void getHerdBenchmarks().then((r) => {
      if (!isError(r)) setBench(r);
    });
  }, []);

  return (
    <Page>
      <PageHeading eyebrow="Upande Livestock · Animals" title="Animals">
        Every animal on the farm, and everything the system holds about each one —
        her herd, her cycle, her calvings and the events behind them.
      </PageHeading>

      {failure && <Notice tone="error">{failure}</Notice>}

      {/* History the farm still owes: animals in a herd their records do not support. */}
      <BackdateNeededBanner />

      <div className="grid min-w-0 gap-5 xl:grid-cols-[minmax(0,300px)_minmax(0,1fr)]">
        {/* ── who to look at ─────────────────────────────────────────── */}
        <aside
          className={cn2(
            "min-w-0 xl:sticky xl:top-6 xl:max-h-[calc(100vh-3rem)]",
            profile && "hidden xl:flex xl:flex-col",
          )}
        >
          {/* On a surface, like everything else on the page. Loose on the
              paper it read as chrome rather than content, and it is the one
              control the page is actually built around. */}
          <Card className="flex min-h-0 flex-col overflow-hidden">
            <CardContent className="flex min-h-0 flex-col p-4">
              <AnimalSearch
                animals={herd}
                selectedId={profile?.id ?? null}
                onSelect={setSelected}
                bulls={bulls}
                onBulls={loadBulls}
              />
            </CardContent>
          </Card>
        </aside>

        {/* ── the record ─────────────────────────────────────────────── */}
        {selected ? (
          <div className="flex min-w-0 flex-col gap-5">
            <button
              type="button"
              onClick={() => setSelected(null)}
              className="flex items-center gap-1.5 self-start text-[12.5px] font-medium text-[var(--sd-muted)] transition-colors hover:text-[var(--sd-ink)] xl:hidden"
            >
              <ChevronLeft className="h-4 w-4" />
              All animals
            </button>

            <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,280px)]">
              {/* the story */}
              <div className="flex min-w-0 flex-col gap-5">
                {!bull && <AnimalBackdateNotice key={`nb-${selected.id}`} animal={selected.id} />}
                {/* FARM-TYPE: the bull calf's weight, feed and value panel is the dairy module's. */}
                {bull && showDairy && <BullPanel animal={selected.id} />}

                {/* FARM-TYPE: a male's cycle card (weight ladder, breeding status) shows with the beef module. */}
                {(!bull || showBeef) && <Card>
                  <CardHeaderRow>
                    <CardHeading>
                      <CardTitle>
                        {kind === "growth" ? "Growth towards market" : kind === "bull" ? "Breeding status" : kind === "unknown" ? "Cycle" : "Where she is in the cycle"}
                      </CardTitle>
                      <CardDescription>
                        {kind === "growth"
                          ? "Liveweight against the stage ladder, with daily gain from the weight records."
                          : kind === "bull"
                            ? "Whether he is at rest or running with females, from where he stands and his services."
                            : kind === "unknown"
                              ? "The cycle depends on sex, which is not recorded for this animal."
                              : "The loop between one calving and the next, drawn to the length each stage actually takes."}
                      </CardDescription>
                    </CardHeading>
                    {profile?.cycle.nextOn && kind === "repro" && (
                      <span className="inline-flex shrink-0 items-center gap-2 rounded-[var(--sd-radius-pill)] bg-[var(--sd-bg-soft)] px-3 py-1.5 text-[12px] text-[var(--sd-muted)]">
                        <CalendarClock className="h-3.5 w-3.5 text-[var(--sd-quiet)]" />
                        {profile.cycle.nextUp}
                        <span className="tabular-nums text-[var(--sd-ink)]">
                          {profile.cycle.nextOn}
                        </span>
                      </span>
                    )}
                  </CardHeaderRow>
                  <CardContent className="pt-0">
                    {!profile ? (
                      <CycleRingSkeleton />
                    ) : kind === "growth" ? (
                      <GrowthLadder cycle={profile.cycle} />
                    ) : kind === "bull" ? (
                      <BullStatus cycle={profile.cycle} />
                    ) : kind === "unknown" ? (
                      <p className="text-[13px] text-[var(--sd-muted)]">{profile.cycle.nextUp}</p>
                    ) : (
                      <CycleRing cycle={profile.cycle} />
                    )}
                  </CardContent>
                </Card>}

                {/* FARM-TYPE: a male's weight, gain and days on feed (beef module, on by default). */}
                {male && showBeef && (
                  <FigureRow>
                    <Figure
                      loading={!profile}
                      label="Weight"
                      value={growth ? String(growth.kg) : "—"}
                      unit={growth ? "kg" : undefined}
                      hint={growth?.weighedOn ? `weighed ${growth.weighedOn}` : "not weighed"}
                    />
                    <Figure
                      loading={!profile}
                      label="Daily gain"
                      value={growth?.adg == null ? "—" : growth.adg.toFixed(2)}
                      unit={growth?.adg == null ? undefined : "kg/d"}
                      hint={profile?.gain?.target_adg_kg ? `target ${profile.gain.target_adg_kg} kg/d` : "from the weight records"}
                    />
                    <Figure
                      loading={!profile}
                      label={kind === "bull" ? "Services" : "Days on feed"}
                      value={kind === "bull" ? String(profile?.kpis.services ?? "—") : growth?.daysOnFeed == null ? "—" : String(growth.daysOnFeed)}
                      hint={kind === "bull" ? "recorded as sire" : "since the move to the feedlot"}
                    />
                  </FigureRow>
                )}

                {!bull && <button
                  type="button"
                  onClick={() => setComparing(true)}
                  // Her figures are what a comparison compares; until they have
                  // arrived there is nothing to open, and a button that opens
                  // nothing is worse than one that is plainly not ready yet.
                  disabled={!profile}
                  className="group w-full rounded-[var(--sd-radius-lg)] text-left transition-shadow enabled:hover:shadow-[var(--sd-shadow-2)]"
                  aria-label={`Compare ${selected.name} against the herd`}
                >
                <FigureRow>
                  <Figure
                    loading={!profile}
                    label="Calvings"
                    value={String(profile?.kpis.parity ?? "—")}
                    hint={profile?.lastCalving ? `last ${profile.lastCalving}` : "none yet"}
                  />
                  <Figure
                    loading={!profile}
                    label="Carried to term"
                    value={
                      profile?.kpis.conceptions
                        ? `${profile.kpis.conceptions - profile.kpis.abortions}/${profile.kpis.conceptions}`
                        : "—"
                    }
                    hint={`${profile?.kpis.abortions ?? 0} ${profile?.kpis.abortions === 1 ? "abortion" : "abortions"}`}
                  />
                  <Figure
                    loading={!profile}
                    label="Conception rate"
                    value={profile?.kpis.conceptionRate == null ? "—" : String(profile.kpis.conceptionRate)}
                    unit={profile?.kpis.conceptionRate == null ? undefined : "%"}
                    hint={`${profile?.kpis.services ?? 0} ${profile?.kpis.services === 1 ? "service" : "services"}`}
                  />
                  {/* FARM-TYPE: days in milk and the lactation yield are the dairy module's. */}
                  {showDairy && <Figure
                    loading={!profile}
                    label="Days in milk"
                    value={profile?.cycle.daysInMilk == null ? "—" : String(profile.cycle.daysInMilk)}
                    hint={
                      profile?.kpis.lactationYield
                        ? `${profile.kpis.lactationYield.toLocaleString()} kg this lactation`
                        : undefined
                    }
                  />}
                </FigureRow>
                </button>}

                {!bull && <div className="-mt-2 flex flex-wrap items-center gap-3">
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={!profile}
                    onClick={() => setComparing(true)}
                  >
                    <BarChart3 className="mr-1.5 h-3.5 w-3.5" />
                    Compare against the herd
                  </Button>
                  {culled[selected.id] && (
                    <span className="inline-flex items-center gap-1.5 text-[12.5px] text-[var(--sd-sev-critical)]">
                      <ShieldAlert className="h-3.5 w-3.5" />
                      Marked for cull review
                    </span>
                  )}
                </div>}

                <Card>
                  <CardHeaderRow>
                    <CardHeading>
                      <CardTitle>{bull || male ? "His life so far" : "Her life so far"}</CardTitle>
                      <CardDescription>
                        {ageFrom(selected.bornOn)} on one line, to scale. The band underneath
                        is the herd {pronouns(selected.sex).subj} was standing in.
                      </CardDescription>
                    </CardHeading>
                  </CardHeaderRow>
                  <CardContent className="pt-0">
                    {profile ? (
                      <LifeTimeline
                        sex={selected.sex}
                        bornOn={profile.bornOn}
                        milestones={profile.milestones}
                        spells={profile.spells}
                      />
                    ) : (
                      <LifeTimelineSkeleton />
                    )}
                  </CardContent>
                </Card>

                {/* FARM-TYPE: her milk and the milk-income finances card are the dairy module's. */}
                {showDairy && !bull && (can.read("Milk Recording") || can.flag("finances")) && <AnimalMilkChart key={`milk-${selected.id}`} animal={selected.id} />}
                {showDairy && (can.flag("stock") || can.flag("accounts") || can.flag("finances")) && <AnimalFinances key={`fin-${selected.id}`} animal={selected.id} />}

                <Card>
                  <CardHeaderRow>
                    <CardHeading>
                      <CardTitle>Everything recorded</CardTitle>
                      <CardDescription>
                        Newest first, grouped by year.
                      </CardDescription>
                    </CardHeading>
                  </CardHeaderRow>
                  <CardContent className="pt-0">
                    {profile ? (
                      <EventFeed milestones={profile.milestones} sex={selected.sex} />
                    ) : (
                      <EventFeedSkeleton />
                    )}
                  </CardContent>
                </Card>
              </div>

              {/* who she is — identity does not scroll */}
              <div className="flex min-w-0 flex-col gap-5 lg:sticky lg:top-6 lg:self-start">
                {profile ? (
                  <AnimalPortrait animal={profile} onInsured={() => reloadProfile(profile.id)} />
                ) : (
                  <AnimalPortraitSkeleton />
                )}
                {/* FARM-TYPE: the dairy's photo gallery (many photos, pick the profile one); a beef
                    farm keeps its strip with one "New profile photo" upload. */}
                {showDairy ? (
                  <PhotoGallery animal={selected.id} profileUrl={profile?.photo} onProfileChanged={() => reloadProfile(selected.id)} />
                ) : (
                  profile && <PhotoStrip key={profile.id} animal={profile.id} upload={{ context: "profile", label: "New profile photo" }} />
                )}
                {/* FARM-TYPE: the family card (dam, sire, every calf) came with the dairy; the beef
                    page did not show one. */}
                {profile && showDairy && <FamilyCard key={profile.id} animal={profile.id} onOpen={(id) => setSelected((cur) => herd.find((h) => h.id === id) ?? cur)} />}
                {profile && <CullTrailCard key={`cull-${profile.id}`} animal={profile.id} />}
                {!bull && <Card>
                  <CardHeaderRow className="pb-0">
                    <CardHeading>
                      <CardTitle className="text-[14px]">How she compares</CardTitle>
                      <CardDescription>Outward is better on every axis.</CardDescription>
                    </CardHeading>
                  </CardHeaderRow>
                  <CardContent>
                    {profile ? <KpiRadar kpis={profile.kpis} /> : <KpiRadarSkeleton />}
                  </CardContent>
                </Card>}
              </div>
            </div>
          </div>
        ) : (
          <Card className="hidden xl:block">
            <CardContent className="flex min-h-[420px] flex-col items-center justify-center gap-2 text-center">
              <p className="text-[15px] font-medium text-[var(--sd-ink)]">
                Pick an animal
              </p>
              <p className="max-w-[36ch] text-[13px] text-[var(--sd-muted)]">
                Search by register number, name or herd. Her cycle, her history and her
                figures open here.
              </p>
            </CardContent>
          </Card>
        )}
      </div>

      {profile && !bull && (
        <CompareDialog
          open={comparing}
          onOpenChange={setComparing}
          subject={profile}
          herd={herd}
          profileFor={(a) => {
            fetchProfile(a.id);
            return profiles[a.id] ?? null;
          }}
          benchmark={benchmarkAxes(bench)}
          onMarkCull={async (reason) => {
            const r = await markCullReview(profile.id, reason);
            if (!isError(r)) setCulled((c) => ({ ...c, [profile.id]: reason }));
          }}
        />
      )}
    </Page>
  );
}

/** Local alias so this file does not import cn just for two call sites. */
function cn2(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}
