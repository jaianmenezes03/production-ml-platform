import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { vi } from "vitest";
import { routes } from "@/app/routes";
import type { History } from "@/evidence/schema";
import { recordedHistory } from "./history";
// The pages load on demand. Loaded here, their size does not count in the time of a test.
import "@/routes/overview";
import "@/routes/playground";
import "@/routes/reviews";
import "@/routes/inference";
import "@/routes/monitoring";
import "@/routes/incidents";
import "@/routes/evaluations";
import "@/routes/deployments";
import "@/routes/registry";
import "@/routes/registry-attempt";
import "@/routes/registry-benchmarks";
import "@/routes/registry-runs";
import "@/routes/registry-version";

export const answer = (body: unknown, status = 200): Response =>
  new Response(typeof body === "string" ? body : JSON.stringify(body), { status });

/** Opens an address with the application routes. Only the file comes from the test. */
export function openPage(path: string, history: History = recordedHistory()) {
  const fetchFile = vi.fn<typeof fetch>(() => Promise.resolve(answer(history)));
  vi.stubGlobal("fetch", fetchFile);
  const client = new QueryClient({ defaultOptions: { queries: { retryDelay: 0 } } });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { fetchFile, router };
}
