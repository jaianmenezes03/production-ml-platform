import { Search } from "lucide-react";
import { Dialog } from "radix-ui";
import { useEffect, useId, useState, type KeyboardEvent } from "react";
import { useNavigate } from "react-router";
import { cn } from "@/lib/cn";
import { SECTIONS, type Page } from "./pages";

const ENTRIES = SECTIONS.flatMap(({ name, pages }) => pages.map((page) => ({ page, group: name })));

const matches = (query: string) => {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return ENTRIES.filter(({ page, group }) => {
    const text = `${page.title} ${page.heading} ${group}`.toLowerCase();
    return words.every((word) => text.includes(word));
  });
};

function PageSearch({ onChoose }: { onChoose: (page: Page) => void }) {
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const id = useId();
  const found = matches(query);

  const onKeyDown = (event: KeyboardEvent) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step !== undefined && found.length > 0) {
      event.preventDefault();
      setActive((active + step + found.length) % found.length);
    }
    const chosen = found[active];
    if (event.key === "Enter" && chosen) {
      event.preventDefault();
      onChoose(chosen.page);
    }
  };

  return (
    <>
      <div className="border-grid flex items-center gap-3 border-b px-4">
        <Search className="text-ink-secondary size-4 shrink-0" aria-hidden />
        <input
          type="text"
          role="combobox"
          aria-label="Search the pages"
          aria-expanded
          aria-controls={`${id}-list`}
          aria-autocomplete="list"
          {...(found[active] && { "aria-activedescendant": `${id}-${active}` })}
          autoComplete="off"
          spellCheck={false}
          placeholder="Search pages…"
          className="placeholder:text-ink-secondary h-12 w-full bg-transparent outline-none"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
          }}
          onKeyDown={onKeyDown}
        />
      </div>
      <ul
        id={`${id}-list`}
        role="listbox"
        aria-label="Pages found"
        className="max-h-80 overflow-y-auto p-2"
      >
        {found.map(({ page, group }, index) => (
          <li
            key={page.path}
            id={`${id}-${index}`}
            role="option"
            aria-selected={index === active}
            className={cn(
              "flex min-h-10 cursor-pointer items-center gap-3 rounded-lg px-3",
              index === active && "bg-selected text-link",
            )}
            onMouseMove={() => {
              setActive(index);
            }}
            onClick={() => {
              onChoose(page);
            }}
          >
            <page.icon className="size-4 shrink-0" aria-hidden />
            <span className="flex-1">{page.title}</span>
            <span className="text-ink-secondary text-xs">{group}</span>
          </li>
        ))}
      </ul>
      <p
        role="status"
        className={cn("text-ink-secondary px-4 pb-4", found.length > 0 && "sr-only")}
      >
        {found.length === 0 ? "No page has this name" : `${found.length} pages`}
      </p>
    </>
  );
}

/** Goes to a page by its name. It searches only pages, because nothing else has a search yet. */
export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    const onKeyDown = (event: globalThis.KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(event.ctrlKey || event.metaKey)) return;
      event.preventDefault();
      setOpen((current) => !current);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <button
          type="button"
          aria-keyshortcuts="Control+K Meta+K"
          className="border-control text-ink-secondary hover:bg-selected bg-subtle flex min-h-10 min-w-10 cursor-pointer items-center justify-center gap-3 rounded-lg border px-3 sm:w-full sm:max-w-2xl sm:justify-start"
        >
          <Search className="size-4 shrink-0" aria-hidden />
          <span className="sr-only flex-1 text-left sm:not-sr-only">Search pages</span>
          <kbd
            aria-hidden
            className="border-grid bg-panel hidden rounded-md border px-1.5 py-0.5 font-sans text-xs sm:block"
          >
            Ctrl K
          </kbd>
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="bg-ink/30 fixed inset-0 z-40" />
        <Dialog.Content
          aria-describedby={undefined}
          className="border-grid bg-panel shadow-raised fixed top-[12vh] left-1/2 z-50 w-[min(36rem,calc(100vw-2rem))] -translate-x-1/2 overflow-hidden rounded-xl border"
        >
          <Dialog.Title className="sr-only">Go to a page</Dialog.Title>
          <PageSearch
            onChoose={(page) => {
              setOpen(false);
              void navigate(page.path);
            }}
          />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
