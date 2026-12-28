import { ErrorState } from "@/components/feedback/states";

/** The details stay in the browser console, because they can hold internal values. */
export function RouteError() {
  return (
    <ErrorState
      title="This page stopped working"
      message="Something failed while the page was being built. Reload it to try again."
      onRetry={() => {
        window.location.reload();
      }}
    />
  );
}
