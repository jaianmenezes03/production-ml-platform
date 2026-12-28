import { PageHeader } from "@/components/data/page-header";
import { TextLink } from "@/components/ui/text-link";

export function NotFound({
  title = "Page not found",
  children,
  to = "/",
  back = "Go to the overview",
}: {
  title?: string;
  children: string;
  to?: string;
  back?: string;
}) {
  return (
    <>
      <PageHeader title={title} description={children} />
      <TextLink to={to}>{back}</TextLink>
    </>
  );
}
