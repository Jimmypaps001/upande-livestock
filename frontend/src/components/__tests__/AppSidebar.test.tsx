import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

/**
 * The sidebar footer's structural contract.
 *
 * There is no browser in this environment, so nothing here claims the footer
 * *looks* pinned. What it does assert is the arrangement that makes it pinned,
 * which is the part that silently regresses: the nav has to live inside the
 * ScrollArea and the footer has to live OUTSIDE it. Move the footer in — or drop
 * the ScrollArea and let SidebarContent scroll itself — and the footer scrolls
 * away with the list, which is exactly the bug this replaces.
 */

const unread = vi.hoisted(() => ({ value: 0 }));
vi.mock("@/hooks/use-notifications", () => ({
  useUnreadNotifications: () => ({
    unread: unread.value,
    refresh: async () => {},
    setUnread: () => {},
  }),
}));

import { AppSidebar, SUBTITLE } from "@/components/AppSidebar";
import { SidebarProvider } from "@/components/ui/sidebar";

beforeAll(() => {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
  // Radix's ScrollArea measures itself; jsdom has no ResizeObserver.
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  window.LIVESTOCK = {
    bootstrap: {
      user: "dairy@upande.com",
      full_name: "Jane Kamau",
      user_image: "",
      site_name: "kaitet",
      roles: [],
    },
  };
});

afterEach(() => {
  unread.value = 0;
  cleanup();
});

function mount() {
  return render(
    <SidebarProvider>
      <AppSidebar view="feeding" onNavigate={() => {}} />
    </SidebarProvider>,
  );
}

function footer(container: HTMLElement): HTMLElement {
  const el = container.querySelector<HTMLElement>('[data-sidebar="footer"]');
  if (!el) throw new Error("no sidebar footer rendered");
  return el;
}

describe("the Concentrate entry follows whether concentrate is in use", () => {
  const concentrateLinks = () =>
    screen.queryAllByRole("link").filter((l) => l.getAttribute("href") === "#/concentrate");

  it("is offered exactly once where concentrate is in use, beside the Ration Editor", () => {
    const { container } = mount();
    expect(concentrateLinks()).toHaveLength(1);
    expect(container.textContent).toContain("Ration Editor");
    expect(container.textContent).not.toContain("Feed Design");
  });

  it("is hidden when no herd eats a pre-made concentrate", () => {
    window.LIVESTOCK = {
      bootstrap: { user: "dairy@upande.com", full_name: "Jane Kamau", premanufacture_concentrate: false },
    };
    try {
      const { container } = mount();
      expect(concentrateLinks()).toHaveLength(0);
      expect(container.textContent).toContain("Ration Editor");
    } finally {
      window.LIVESTOCK = {
        bootstrap: { user: "dairy@upande.com", full_name: "Jane Kamau", user_image: "", site_name: "kaitet", roles: [] },
      };
    }
  });
});

describe("sidebar footer", () => {
  it("sits outside the scrolling nav, so the nav can scroll under it", () => {
    const { container } = mount();
    const content = container.querySelector<HTMLElement>('[data-sidebar="content"]')!;
    const scroller = content.querySelector<HTMLElement>('[data-slot="scroll-area"]')!;
    const viewport = scroller.querySelector<HTMLElement>(
      '[data-slot="scroll-area-viewport"]',
    )!;

    // The nav really is inside the scrolling viewport…
    expect(viewport.textContent).toContain("Milking");
    // …and the footer really is not.
    expect(scroller.contains(footer(container))).toBe(false);
    // The only flexible row is the content; the footer is pushed to the bottom
    // of the card and the content is the thing that gives.
    expect(content.className).toContain("flex-1");
    expect(content.className).toContain("min-h-0");
    expect(footer(container).className).toContain("mt-auto");
  });

  it("carries notifications, collapse and back-to-desk, each with a title", () => {
    const { container } = mount();
    const f = footer(container);
    const titles = Array.from(f.querySelectorAll("[title]")).map((e) =>
      e.getAttribute("title"),
    );
    // Icon mode hides every label, so each footer row must be identifiable by
    // hover alone.
    expect(titles).toContain("Notifications");
    expect(titles).toContain("Collapse sidebar");
    expect(titles.some((t) => t?.startsWith("Back to Desk"))).toBe(true);
    expect(titles.some((t) => t?.includes("dairy@upande.com"))).toBe(true);
  });

  it("sends Back to Desk to the Frappe desk with a real page load", () => {
    const { container } = mount();
    const link = footer(container).querySelector<HTMLAnchorElement>('a[href="/app"]')!;
    expect(link).toBeTruthy();
    expect(link.textContent).toContain("Back to Desk");
  });

  it("shows the profile chip beside it", () => {
    const { container } = mount();
    expect(footer(container).textContent).toContain("Jane Kamau");
  });

  it("renders no badge at zero unread", () => {
    const { container } = mount();
    expect(footer(container).querySelector("[aria-label$='unread']")).toBeNull();
  });

  it("renders the badge once there is something to read, and caps it at 99+", () => {
    unread.value = 3;
    const first = mount();
    expect(
      footer(first.container).querySelector("[aria-label='3 unread']")?.textContent,
    ).toBe("3");
    cleanup();

    unread.value = 250;
    const second = mount();
    expect(
      footer(second.container).querySelector("[aria-label='250 unread']")?.textContent,
    ).toBe("99+");
  });
});

describe("sidebar nav", () => {
  it("lists Milking as a built page rather than a placeholder", () => {
    mount();
    const link = screen.getByRole("link", { name: /Milking/ });
    expect(link.getAttribute("href")).toBe("#/milking");
    expect(link.querySelector("span")?.className).not.toContain("sd-quiet");
  });
});

describe("sidebar for a user limited to the quality screens", () => {
  const as = (roles: string[]) => {
    window.LIVESTOCK = {
      bootstrap: { user: "lab@upande.com", full_name: "Lab", user_image: "", site_name: "kaitet", roles },
    };
  };
  const hrefs = () =>
    screen.queryAllByRole("link").map((l) => l.getAttribute("href"));

  afterEach(() => as([]));

  it("lists Quality and Feed vs quality and no other screen, notifications included", () => {
    as(["Livestock Quality", "All"]);
    const { container } = mount();
    const nav = hrefs().filter((h) => h?.startsWith("#/"));
    expect(nav).toEqual(["#/quality", "#/feed-quality"]);
    // The sections left empty are not shown as bare headings.
    expect(container.textContent).not.toContain("Milking");
    expect(container.textContent).not.toContain("Animals");
    expect(container.textContent).not.toContain("Feeding");
    expect(container.textContent).not.toContain("Notifications");
    // The shell still carries collapse and back to desk.
    expect(container.textContent).toContain("Back to Desk");
  });

  it("lists everything for a manager who also holds the quality role", () => {
    as(["Livestock Quality", "Livestock Manager"]);
    mount();
    const nav = hrefs();
    for (const h of ["#/feeding", "#/quality", "#/animals", "#/notifications", "#/settings"]) {
      expect(nav).toContain(h);
    }
  });

  it("lists everything when no livestock role is in the bootstrap", () => {
    as([]);
    mount();
    expect(hrefs()).toContain("#/feeding");
  });
});

describe("sidebar event order", () => {
  it("lists servicing, then health, then quality, in the catalog order", () => {
    const { container } = mount();
    const labels = [...container.querySelectorAll('[data-sidebar="group-label"]')].map((n) => n.textContent);
    const i = labels.indexOf("Servicing");
    expect(labels.slice(i, i + 3)).toEqual(["Servicing", "Health", "Quality"]);
    const text = container.textContent || "";
    const order = ["Heat detection", "Service", "Pregnancy diagnosis", "Abortion", "Calving",
      "Check-up", "Case files", "Treatment", "Quality recording"].map((t) => text.indexOf(t));
    expect(order.every((n) => n >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
  });
});

describe("sidebar brand and fit", () => {
  it("shows the farm subtitle under the product name", () => {
    // FARM-TYPE: "Livestock" until the farm type comes from settings.
    const { container } = mount();
    expect(container.textContent).toContain("Upande Livestock");
    expect(SUBTITLE).toBe("Livestock");
    expect(container.textContent).toMatch(/Upande Livestock\s*Livestock/);
    expect(container.textContent).not.toMatch(/Herd & Dairy Operations/i);
  });

  it("wraps long labels and keeps the row wrapper from outgrowing the viewport", () => {
    const { container } = mount();
    const scroll = container.querySelector('[data-slot="scroll-area"]') as HTMLElement;
    expect(scroll.className).toContain("[&>[data-radix-scroll-area-viewport]>div]:!block");
    const label = [...container.querySelectorAll('[data-sidebar="menu-button"] span')].find(
      (s) => s.textContent === "Pregnancy diagnosis",
    ) as HTMLElement;
    expect(label.className).toContain("!whitespace-normal");
    expect(label.className).toContain("!overflow-visible");
  });
});
