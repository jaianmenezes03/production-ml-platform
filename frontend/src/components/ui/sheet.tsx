import { XIcon } from "@phosphor-icons/react/dist/csr/X";
import { Dialog } from "radix-ui";
import type { ReactNode } from "react";
import { Button } from "./button";

/** A panel from the side. It keeps the focus inside, and Escape closes it. */
export function Sheet({
  open,
  onOpenChange,
  title,
  trigger,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  trigger: ReactNode;
  children: ReactNode;
}) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Trigger asChild>{trigger}</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="bg-ink/40 fixed inset-0 z-40" />
        <Dialog.Content
          aria-describedby={undefined}
          className="bg-panel fixed inset-y-0 left-0 z-50 w-72 max-w-[85vw] overflow-y-auto p-4"
        >
          <div className="mb-4 flex items-center justify-between">
            <Dialog.Title className="font-semibold">{title}</Dialog.Title>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Close the menu">
                <XIcon weight="bold" size={18} aria-hidden />
              </Button>
            </Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
