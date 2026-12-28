import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";

/** Only says that it copied after the browser did. */
export function CopyButton({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState<string>();
  const done = copied === value;
  const Icon = done ? Check : Copy;
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={done ? `${label}, copied` : label}
      onClick={() => {
        navigator.clipboard.writeText(value).then(
          () => {
            setCopied(value);
          },
          () => {
            setCopied(undefined);
          },
        );
      }}
    >
      <Icon className="size-4" aria-hidden />
    </Button>
  );
}
