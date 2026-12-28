import { FlaskConical, Layers, Menu } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Outlet, ScrollRestoration, useLocation } from "react-router";
import { useDesignFixture } from "@/components/data/design-profile";
import { TopBarSlot } from "@/components/data/top-bar";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import { Brand } from "./brand";
import { Breadcrumbs } from "./breadcrumbs";
import { CommandPalette } from "./command-palette";
import { Navigation } from "./navigation";

/** There is one workspace, so this is a label and not a choice. */
function Workspace() {
  const fixture = useDesignFixture();
  return (
    <p className="border-grid bg-panel mb-6 flex min-h-10 items-center gap-2.5 rounded-lg border px-3 font-medium">
      <Layers className="size-4 shrink-0" aria-hidden />
      fraudops. / {fixture ? "Design fixture" : "Local"}
    </p>
  );
}

function DesignNotice() {
  return (
    <p
      role="note"
      className="border-rose/20 bg-rose-soft text-rose mb-5 flex items-start gap-2 rounded-lg border px-3 py-2 text-[0.8125rem]"
    >
      <FlaskConical className="mt-0.5 size-4 shrink-0" aria-hidden />
      <span>
        Design profile. What is marked as an illustrative fixture was made up for the design, and
        nothing was executed.
      </span>
    </p>
  );
}

export function Layout() {
  const [menuOpen, setMenuOpen] = useState(false);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const { pathname } = useLocation();
  const fixture = useDesignFixture();
  const main = useRef<HTMLElement>(null);
  const shown = useRef(pathname);

  // A screen reader only notices a new page if the focus moves to it.
  useEffect(() => {
    if (shown.current === pathname) return;
    shown.current = pathname;
    main.current?.focus({ preventScroll: true });
  }, [pathname]);

  return (
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[15.5rem_minmax(0,1fr)]">
      <a
        href="#main"
        className="bg-panel text-link shadow-raised sr-only z-50 rounded-md p-3 focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to the content
      </a>
      <aside className="border-grid bg-panel hidden border-r lg:block">
        <div className="sticky top-0 flex h-dvh flex-col overflow-y-auto px-3 pb-4">
          <div className="mb-3 flex h-15 shrink-0 items-center px-3">
            <Brand />
          </div>
          <Workspace />
          <Navigation />
          <p className="text-ink-secondary mt-auto px-3.5 pt-6 text-xs">
            Read only. Simulated data.
          </p>
        </div>
      </aside>
      <div className="min-w-0">
        <header className="border-grid bg-panel sticky top-0 z-30 flex h-15 items-center gap-3 border-b px-4 sm:px-6">
          <div className="-ml-2 lg:hidden">
            <Sheet
              open={menuOpen}
              onOpenChange={setMenuOpen}
              title="Menu"
              trigger={
                <Button variant="ghost" size="icon" aria-label="Open the menu">
                  <Menu className="size-5" aria-hidden />
                </Button>
              }
            >
              <Navigation
                onNavigate={() => {
                  setMenuOpen(false);
                }}
              />
            </Sheet>
          </div>
          <div className="min-w-0 flex-1">
            <CommandPalette />
          </div>
          <div ref={setSlot} className="shrink-0" />
        </header>
        <main
          id="main"
          ref={main}
          tabIndex={-1}
          className="mx-auto w-full max-w-[100rem] scroll-mt-15 px-4 py-5 outline-none sm:px-6"
        >
          {fixture && <DesignNotice />}
          <Breadcrumbs pathname={pathname} />
          <TopBarSlot value={slot}>
            <Outlet />
          </TopBarSlot>
        </main>
      </div>
      <ScrollRestoration />
    </div>
  );
}
