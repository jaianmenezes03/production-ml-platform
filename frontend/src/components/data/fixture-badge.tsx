import { FlaskConical } from "lucide-react";
import { Badge } from "@/components/ui/badge";

export function FixtureBadge({ children = "Illustrative fixture" }: { children?: string }) {
  return (
    <Badge tone="rose">
      <FlaskConical className="size-3" aria-hidden />
      {children}
    </Badge>
  );
}
