import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createMemoryRouter, type RouteObject } from "react-router";
import { RouterProvider } from "react-router/dom";
import { vi } from "vitest";
import { DesignLayout, designRoutes } from "@/app/design-routes";
import { routes, routesWith } from "@/app/routes";
import benchmarkUrl from "@/evidence/history-benchmark.json?url";
import releasesUrl from "@/evidence/history-releases.json?url&no-inline";
import type { History } from "@/evidence/schema";
import { recordedBenchmark, recordedHistory, recordedReleases } from "./history";
// The pages load on demand. Loaded here, their size does not count in the time of a test.
import "@/routes/benchmarks";
import "@/routes/deployments";
import "@/routes/evaluations";
import "@/routes/incident";
import "@/routes/incidents";
import "@/routes/inference";
import "@/routes/model-attempt";
import "@/routes/model-promotion";
import "@/routes/model-runs";
import "@/routes/model-version";
import "@/routes/model-versions";
import "@/routes/models";
import "@/routes/monitoring";
import "@/routes/overview";
import "@/routes/playground";
import "@/routes/releases";
import "@/routes/results";
import "@/routes/reviews";

export const answer = (body: unknown, status = 200): Response =>
  new Response(typeof body === "string" ? body : JSON.stringify(body), { status });

function open(application: RouteObject[], path: string, history: History) {
  const fetchFile = vi.fn<typeof fetch>((address) => {
    if (address === benchmarkUrl) return Promise.resolve(answer(recordedBenchmark()));
    if (address === releasesUrl) return Promise.resolve(answer(recordedReleases()));
    return Promise.resolve(answer(history));
  });
  vi.stubGlobal("fetch", fetchFile);
  const client = new QueryClient({ defaultOptions: { queries: { retryDelay: 0 } } });
  const router = createMemoryRouter(application, { initialEntries: [path] });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { fetchFile, router };
}

/** Opens an address with the application routes. Only the files come from the test. */
export const openPage = (path: string, history: History = recordedHistory()) =>
  open(routes, path, history);

/** The same address in the design profile, where the made-up values are. */
export const openDesignPage = (path: string) =>
  open(routesWith(<DesignLayout />, designRoutes), path, recordedHistory());
