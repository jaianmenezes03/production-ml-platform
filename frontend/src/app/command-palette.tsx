import { Search } from "lucide-react";
import { Dialog } from "radix-ui";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { PAGES } from "./pages";

export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const previous = useRef<HTMLElement | null>(null);
  const navigate = useNavigate();
  const listId = useId();

  const results = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (needle === "") return PAGES;
    return PAGES.filter((page) => page.title.toLowerCase().includes(needle));
  }, [query]);

  const close = () => {
    setOpen(false);
    setQuery("");
    setActive(0);
  };

  const go = (path: string) => {
    close();
    void navigate(path);
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        previous.current =
          document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setOpen((current) => !current);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  useEffect(() => {
    if (!open) previous.current?.focus();
  }, [open]);

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (next) {
          previous.current =
            document.activeElement instanceof HTMLElement ? document.activeElement : null;
          setOpen(true);
        } else close();
      }}
    >
      <Dialog.Trigger asChild>
        <Button
          variant="ghost"
          className="border-grid bg-subtle text-ink-secondary hover:text-ink min-h-9 min-w-10 justify-between border px-3 font-normal sm:min-w-56"
        >
          <span className="flex items-center gap-2">
            <Search className="size-4" aria-hidden />
            <span className="sm:hidden">Search</span>
            <span className="hidden sm:inline">Search or run a command…</span>
          </span>
          <kbd className="border-grid bg-panel hidden rounded border px-1.5 font-mono text-[0.6875rem] sm:inline">
            ⌘ K
          </kbd>
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="bg-ink/30 fixed inset-0 z-40" />
        <Dialog.Content
          aria-describedby={undefined}
          className="border-grid bg-panel shadow-raised fixed top-[12vh] left-1/2 z-50 w-[min(36rem,calc(100vw-2rem))] -translate-x-1/2 rounded-xl border p-3"
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            input.current?.focus();
          }}
        >
          <Dialog.Title className="sr-only">Search or run a command</Dialog.Title>
          <input
            ref={input}
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActive(0);
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                setActive((index) => Math.min(index + 1, Math.max(results.length - 1, 0)));
              }
              if (event.key === "ArrowUp") {
                event.preventDefault();
                setActive((index) => Math.max(index - 1, 0));
              }
              if (event.key === "Enter") {
                event.preventDefault();
                const page = results[active];
                if (page) go(page.path);
              }
            }}
            placeholder="Go to a page"
            aria-controls={listId}
            aria-autocomplete="list"
            className="border-grid bg-page mb-2 min-h-10 w-full rounded-lg border px-3"
          />
          <ul
            id={listId}
            role="listbox"
            aria-label="Pages"
            className="max-h-[28rem] overflow-y-auto"
          >
            {results.length === 0 ? (
              <li className="text-ink-secondary px-3 py-2">No page matches that name.</li>
            ) : (
              results.map((page, index) => (
                <li key={page.path} role="option" aria-selected={index === active}>
                  <button
                    type="button"
                    className={cn(
                      "flex min-h-10 w-full items-center rounded-lg px-3 text-left",
                      index === active ? "bg-selected text-link" : "hover:bg-subtle",
                    )}
                    onMouseEnter={() => {
                      setActive(index);
                    }}
                    onClick={() => {
                      go(page.path);
                    }}
                  >
                    {page.title}
                  </button>
                </li>
              ))
            )}
          </ul>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
