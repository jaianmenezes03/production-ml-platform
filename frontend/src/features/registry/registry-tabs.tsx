import { TabLinks } from "@/components/ui/tab-link";

const TABS = [
  { id: "versions", to: "/models/versions", label: "Versions" },
  { id: "compare", to: "/models", label: "Compare" },
  { id: "promotion", to: "/models/promotion", label: "Promotion evidence" },
] as const;

export function RegistryTabs({ current }: { current: (typeof TABS)[number]["id"] }) {
  return (
    <TabLinks
      label="Views of the registry"
      tabs={TABS.map(({ id, to, label }) => ({ to, label, active: id === current }))}
    />
  );
}
