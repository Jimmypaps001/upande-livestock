import { useEffect, useRef, useState } from "react";
import {
  FlaskConical,
  Activity,
  ArrowRightLeft,
  Baby,
  Beaker,
  Bell,
  Coins,
  ClipboardList,
  ClipboardPen,
  Droplets,
  HardHat,
  FileText,
  Heart,
  HeartPulse,
  Home,
  LayoutDashboard,
  Milk,
  PanelLeftClose,
  PanelLeftOpen,
  Scale,
  Scissors,
  ShoppingCart,
  Settings as SettingsIcon,
  Stethoscope,
  Sun,
  Trash2,
  TrendingDown,
  Utensils,
  Warehouse,
  Wheat,
  CalendarClock,
  TrendingUp,
  UserRound,
  Dna,
  ShieldCheck,
  ClipboardCheck,
  Map as MapIcon,
  PawPrint,
} from "lucide-react";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarSeparator,
  useSidebar,
} from "@/components/ui/sidebar";
import { ScrollArea } from "@/components/ui/scroll-area";
import { iconByName, viewEntry } from "@/lib/event-icons";
import { SidebarUser } from "@/components/SidebarUser";
import { useUnreadNotifications } from "@/hooks/use-notifications";
import { viewAllowed, viewOpen } from "@/lib/roles";
import { routeHash, type View } from "@/lib/router";
import { cn } from "@/lib/utils";
import upandeLogo from "@/assets/upande_logo.png";

/** The line under the product name.
 *  FARM-TYPE: one app serves dairy and beef farms; this becomes the farm type
 *  (from Livestock Settings / onboarding) once that exists. */
export const SUBTITLE = "Livestock";

type IconType = React.ComponentType<{ className?: string }>;

type NavItem = { view: View; label: string; icon: IconType; hint?: string };
type NavSection = { label: string; items: NavItem[] };

/**
 * The surfaces that exist on the farm today, so the shape of the app is
 * visible from the first slice. What is not built yet routes to a placeholder
 * that says so rather than miming a screen that does not work — see
 * pages/Stub.tsx.
 */
/** A nav entry whose icon comes from the shared event catalog (lib/event-icons). */
const TITLE: Partial<Record<View, string>> = {
  heat: "Heat detection",
  diagnosis: "Pregnancy diagnosis",
  "check-up": "Check-up",
  "health-case": "Case files",
  quality: "Quality recording",
  husbandry: "Husbandry",
  culling: "Culling",
  "drying-off": "Drying off",
};
function ev(view: View, hint?: string): NavItem {
  const e = viewEntry(view)!;
  return { view, label: TITLE[view] ?? e.label, icon: iconByName(e.icon), hint };
}

export const NAV: NavSection[] = [
  {
    label: "Herd",
    items: [
      {
        view: "dashboard",
        label: "Dashboard",
        icon: LayoutDashboard,
        hint: "Milk, head count, weight and gain per herd",
      },
      { view: "animals", label: "Animals", icon: ClipboardList },
      {
        view: "shoats",
        label: "Shoats",
        icon: PawPrint,
        hint: "Sheep and goats by number: head, weights, breeding, treatments",
      },
      {
        view: "performance",
        label: "Bull Performance",
        icon: TrendingUp,
        hint: "Who is putting on weight fastest",
      },
      { view: "events", label: "Events", icon: Activity },
      { view: "health", label: "Health", icon: HeartPulse },
      { view: "production", label: "Production", icon: Milk },
      { view: "reports", label: "Reports", icon: FileText },
      {
        view: "transactions",
        label: "Transactions",
        icon: CalendarClock,
        hint: "Stock entries still in draft",
      },
    ],
  },
  {
    label: "Production",
    items: [
      {
        view: "forecast",
        label: "Forecast",
        icon: TrendingUp,
        hint: "When bulls will be ready, against buyer commitments, and the feed to get them there",
      },
      {
        view: "paddocks",
        label: "Paddock Map",
        icon: MapIcon,
        hint: "Which herd stands on which paddock or pen",
      },
    ],
  },
  {
    label: "Costs",
    items: [
      {
        view: "costs",
        label: "Cost per Animal",
        icon: Coins,
        hint: "Feed, medicine, labour and fuel per animal per day",
      },
      {
        view: "labour",
        label: "Daily Labour",
        icon: HardHat,
        hint: "Who worked on the farm today, at what rate",
      },
    ],
  },
  {
    label: "Feeding",
    items: [
      {
        ...ev("feeding", "Mix and issue the day's feed — one herd, or every herd at once"),
      },
      {
        view: "ration-editor",
        label: "Ration Editor",
        icon: FlaskConical,
        hint: "Design what a herd eats, or a concentrate, with its nutrition in view",
      },
      {
        view: "concentrate",
        label: "Concentrate",
        icon: Wheat,
        hint: "Mix a concentrate batch for the store",
      },
      {
        view: "stock",
        label: "Feed in Store",
        icon: Warehouse,
        hint: "What the feed stores are holding",
      },
      {
        view: "feed-report",
        label: "Daily Feed Report",
        icon: ClipboardList,
        hint: "What each animal was fed against its plan, with its weight and gain",
      },
      {
        view: "rations",
        label: "Rations",
        icon: ClipboardPen,
        hint: "Which recipe each herd was actually fed, day by day, and the milk beside it",
      },
      {
        view: "procurement",
        label: "Procurement",
        icon: ShoppingCart,
        hint: "What to buy to keep the herds fed, in one request",
      },
    ],
  },
  {
    label: "Servicing",
    items: [ev("heat"), ev("service"), ev("diagnosis"), ev("abortion"), ev("calving")],
  },
  {
    label: "Health",
    items: [ev("check-up"), ev("health-case"), ev("treatment")],
  },
  {
    label: "Quality",
    items: [
      ev("quality", "File the creamery's figures against a milking"),
      {
        view: "feed-quality",
        label: "Quality & Feed",
        icon: TrendingUp,
        hint: "Milk quality beside each herd's ration",
      },
    ],
  },
  {
    label: "Operations",
    items: [
      ev("milking", "Record what a herd gave at one milking"),
      ev("movement"),
      ev("weight"),
      ev("drying-off"),
      ev("husbandry"),
      { view: "herds", label: "Herds", icon: Home },
      ev("culling"),
      {
        view: "approvals",
        label: "Approvals",
        icon: ClipboardCheck,
        hint: "Animals proposed for culling, sale values and disposal forms for the CEO",
      },
    ],
  },
  {
    label: "People",
    items: [
      {
        view: "vets",
        label: "Vets",
        icon: UserRound,
        hint: "Each vet's work for a period, and adding one",
      },
      {
        view: "sires",
        label: "Sires",
        icon: Dna,
        hint: "The bulls and straws a service can name",
      },
    ],
  },
  {
    label: "Configuration",
    items: [
      {
        view: "insurance",
        label: "Insurance",
        icon: ShieldCheck,
        hint: "Who is under cover, what is expiring, and adding cover",
      },
    ],
  },
];

/**
 * The sections and entries this user is shown on this farm.
 *
 * The Concentrate window only where some herd eats a pre-made concentrate
 * (lib/roles: concentratesInUse); a nutritionist-only user is shown the feed
 * screens alone. The same rule guards the route in App, so a hidden entry is
 * also an unreachable one. Empty sections are dropped.
 */
export function visibleNav(open: (view: View) => boolean = (v) => viewOpen(v)): NavSection[] {
  return NAV.map((section) => ({
    ...section,
    items: section.items.filter((item) => open(item.view)),
  })).filter((section) => section.items.length > 0);
}

/** Which views this slice actually implements. The rest render a placeholder. */
export const BUILT_VIEWS: ReadonlySet<View> = new Set<View>([
  "dashboard",
  "feeding",
  "concentrate",
  "stock",
  "rations",
  "feed-report",
  "ration-editor",
  "procurement",
  "herds",
  "service",
  "diagnosis",
  "abortion",
  "drying-off",
  "heat",
  "check-up",
  "health-case",
  "weight",
  "paddocks",
  "shoats",
  "husbandry",
  "movement",
  "calving",
  "treatment",
  "events",
  "production",
  "reports",
  "health",
  "culling",
  "approvals",
  "settings",
  "notifications",
  "milking",
  "quality",
  "animals",
  "transactions",
  "feed-quality",
  "vets",
  "sires",
  "insurance",
  "performance",
  "forecast",
  "costs",
  "labour",
]);

export function AppSidebar({
  view,
  onNavigate,
}: {
  view: View;
  onNavigate: (next: View) => void;
}) {
  const { state, toggle } = useSidebar();
  const collapsed = state === "collapsed";
  const { unread } = useUnreadNotifications();

  // The footer is pinned: SidebarContent is the only flexible row in the card
  // (flex-1 min-h-0, overflow hidden) and the nav scrolls INSIDE the ScrollArea
  // it holds, so the footer below it never moves. `moreBelow` is the visual half
  // of that promise — the top border and shadow appear only while nav items are
  // still hidden under the footer, so it reads as sitting over a scrolling list
  // rather than as a permanent rule.
  const navRef = useRef<HTMLDivElement>(null);
  const [moreBelow, setMoreBelow] = useState(false);
  useEffect(() => {
    const vp = navRef.current?.querySelector<HTMLElement>(
      '[data-slot="scroll-area-viewport"]',
    );
    if (!vp) return;
    const update = () =>
      setMoreBelow(vp.scrollHeight - vp.scrollTop - vp.clientHeight > 1);
    update();
    vp.addEventListener("scroll", update, { passive: true });
    // ResizeObserver is not in every test environment, and a missing shadow is
    // not worth a blank sidebar.
    const RO = typeof ResizeObserver === "function" ? ResizeObserver : null;
    const ro = RO ? new RO(update) : null;
    if (ro) {
      ro.observe(vp);
      if (vp.firstElementChild) ro.observe(vp.firstElementChild);
    }
    return () => {
      vp.removeEventListener("scroll", update);
      ro?.disconnect();
    };
  }, [collapsed]);

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader>
        {/* Brand — prominent logo, thin divider, product name with an uppercase
            letter-spaced eyebrow beneath it. */}
        <div className="flex items-center gap-2.5 group-data-[collapsible=icon]:justify-center group-data-[collapsible=icon]:gap-0">
          {/* Logo links back to the Frappe desk (/app). */}
          <a
            href="/app"
            title="Open Frappe Desk"
            className="flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-full bg-background p-1.5 ring-1 ring-border/60 transition-[box-shadow] hover:ring-2 hover:ring-border group-data-[collapsible=icon]:size-[3rem]"
          >
            <img
              src={upandeLogo}
              alt="Upande"
              className="size-full object-contain"
            />
          </a>
          <div className="h-6 w-px shrink-0 bg-border group-data-[collapsible=icon]:hidden" />
          {/* Always rendered, hidden via CSS so the width animation plays around
              it without React inserting/removing nodes mid-transition. */}
          <div
            className={cn(
              "grid min-w-0 flex-1 text-left leading-tight",
              // `hidden` is not animatable, so the name vanished on the first
              // frame and the rail spent the next 260ms closing over the space
              // it left. A 1fr -> 0fr column never measures the text, so there
              // is nothing for it to jump to either.
              "overflow-hidden",
              "grid-cols-[1fr] opacity-100",
              "group-data-[collapsible=icon]:grid-cols-[0fr] group-data-[collapsible=icon]:opacity-0",
            )}
          >
            <span className="truncate text-sm font-semibold tracking-[-0.01em] text-foreground">
              Upande Livestock
            </span>
            <span className="mt-0.5 truncate text-[10px] font-medium uppercase tracking-[0.16em] text-[var(--sd-quiet)]">
              {SUBTITLE}
            </span>
          </div>
        </div>
      </SidebarHeader>
      <SidebarSeparator />
      <SidebarContent
        ref={navRef}
        className="overflow-hidden p-0 group-data-[collapsible=icon]:p-0"
      >
        <ScrollArea
          className={cn(
            "h-full w-full",
            // Always block (not only collapsed): the table wrapper otherwise
            // grows past the viewport and the active pill is cut at the right.
            "[&>[data-radix-scroll-area-viewport]>div]:!block",
            // Radix wraps viewport content in a `display: table` div, which
            // sizes to its content rather than to the viewport. Collapsed, the
            // labels are hidden but still measure, so that div keeps the
            // EXPANDED width and every row is laid out against its left edge
            // instead of the rail's centre. Forcing it to block lets it take
            // the rail's width, so the rows have somewhere symmetrical to sit.
          )}
        >
          <div
            className={cn(
              "flex flex-col gap-1 p-2",
              // Collapsed, this padding IS the centring. A row is 27.2px in
              // a 51px rail, so it wants (51 - 27.2) / 2 = 11.9px either
              // side, less the 1px the scroll viewport insets.
              "group-data-[collapsible=icon]:p-[0.8rem]",
            )}
          >
            {/* Only the screens this user may open on this farm: a user limited to
                some screens (Livestock Quality, Livestock Nutritionist) is shown them
                alone; a section left with nothing is not shown at all. */}
            {visibleNav()
              .map((section) => (
              <SidebarGroup key={section.label}>
                <SidebarGroupLabel>{section.label}</SidebarGroupLabel>
                <SidebarGroupContent>
                  <SidebarMenu>
                    {section.items.map((item) => {
                      const Icon = item.icon;
                      const built = BUILT_VIEWS.has(item.view);
                      return (
                        <SidebarMenuItem key={item.view}>
                          <SidebarMenuButton
                            asChild
                            isActive={view === item.view}
                            title={
                              item.hint ||
                              (built ? item.label : `${item.label} — not built yet`)
                            }
                          >
                            <a
                              href={routeHash(item.view)}
                              onClick={(e) => {
                                e.preventDefault();
                                onNavigate(item.view);
                              }}
                            >
                              <Icon className="h-4 w-4" />
                              <span
                                className={cn(
                                  // Wrap a long label rather than clip it;
                                  // collapsed, the label is hidden anyway.
                                  "!whitespace-normal !overflow-visible leading-snug group-data-[collapsible=icon]:!whitespace-nowrap",
                                  !built && "text-[var(--sd-quiet)]",
                                )}
                              >
                                {item.label}
                              </span>
                            </a>
                          </SidebarMenuButton>
                        </SidebarMenuItem>
                      );
                    })}
                  </SidebarMenu>
                </SidebarGroupContent>
              </SidebarGroup>
            ))}
          </div>
        </ScrollArea>
      </SidebarContent>
      <SidebarFooter
        className={cn(
          "transition-shadow duration-200",
          moreBelow &&
            "border-t border-sidebar-border shadow-[0_-6px_14px_-10px_rgba(10,10,10,0.16)]",
        )}
      >
        {/* Notifications — a normal sidebar item, pinned to the footer rather
            than listed under Herd: it is not a part of the herd, it is how the
            herd reaches you, and it must stay reachable without scrolling. */}
        {viewAllowed("notifications") && (
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              asChild
              isActive={view === "notifications"}
              className="relative"
              title={
                unread
                  ? `${unread} unread notification${unread === 1 ? "" : "s"}`
                  : "Notifications"
              }
            >
              <a
                href={routeHash("notifications")}
                onClick={(e) => {
                  e.preventDefault();
                  onNavigate("notifications");
                }}
              >
                <Bell className="h-4 w-4" />
                <span>Notifications</span>
                {/* Never rendered at zero — a badge showing 0 is noise that
                    trains the eye to ignore the one that matters. Collapsed, it
                    rides the corner of the bell instead of the row's end. */}
                {unread > 0 && (
                  <span
                    aria-label={`${unread} unread`}
                    className="ml-auto inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--sd-sev-critical)] px-1 text-[10px] font-semibold tabular-nums text-white group-data-[collapsible=icon]:absolute group-data-[collapsible=icon]:top-0 group-data-[collapsible=icon]:right-0 group-data-[collapsible=icon]:ml-0"
                  >
                    {unread > 99 ? "99+" : unread}
                  </span>
                )}
              </a>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
        )}
        {viewAllowed("notifications") && <SidebarSeparator />}

        {/* Settings — pinned to the bottom with a gear, like most apps: it is
            where the farm's rules live, not a place the day's work goes. */}
        {viewAllowed("settings") && (
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton
                asChild
                isActive={view === "settings"}
                title="Settings — the rules the whole farm runs on"
              >
                <a
                  href={routeHash("settings")}
                  onClick={(e) => {
                    e.preventDefault();
                    onNavigate("settings");
                  }}
                >
                  <SettingsIcon className="h-4 w-4" />
                  <span>Settings</span>
                </a>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        )}
        {viewAllowed("settings") && <SidebarSeparator />}

        {/* Collapse / Expand — a normal sidebar item, pinned here. The label
            follows the state so the rail's one visible word is never a lie. */}
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton
              onClick={toggle}
              title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4" />
              ) : (
                <PanelLeftClose className="h-4 w-4" />
              )}
              <span>{collapsed ? "Expand" : "Collapse"}</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
        <SidebarSeparator />

        {/* Back to Desk, beside the profile chip: a full page load out of this
            app and into Frappe's own workspace at /app. It sits here rather
            than in the nav above because it is not one of this app's surfaces —
            and because somebody new to the app must be able to leave it without
            hunting. A plain <a href>, deliberately: the desk is a different
            document, not a hash route. */}
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton asChild title="Back to Desk — the Frappe workspace at /app">
              {/* No loading cover on the way out: Frappe raises its own the
                  moment /app starts loading, and two covers handing over to
                  each other is one more than the crossing needs. */}
              <a href="/app">
                <Home className="h-4 w-4" />
                <span>Back to Desk</span>
              </a>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
        <SidebarUser />
      </SidebarFooter>
    </Sidebar>
  );
}
