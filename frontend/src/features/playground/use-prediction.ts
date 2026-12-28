import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { predict, type Outcome } from "@/api/client";
import type { PredictionRequest } from "@/api/contract";
import { useDesignFixture } from "@/components/data/design-profile";

export interface Exchange {
  request: PredictionRequest;
  outcome: Outcome;
}

/** One request at a time, sent once. Only the reader sends it again. */
export function usePrediction() {
  const fixture = useDesignFixture();
  const running = useRef<AbortController>(null);
  const { mutateAsync, data, isPending } = useMutation({
    // The service can be on this machine, so being offline does not matter.
    networkMode: "always",
    mutationFn: async (request: PredictionRequest): Promise<Exchange> => {
      const controller = new AbortController();
      running.current = controller;
      const outcome = fixture
        ? fixture.predict(request)
        : await predict(request, controller.signal);
      running.current = null;
      return { request, outcome };
    },
  });

  // Nobody would see the answer after leaving the page.
  useEffect(() => () => running.current?.abort(), []);

  return {
    exchange: data,
    isPending,
    /** Nothing when a request is still running. */
    send: async (request: PredictionRequest): Promise<Outcome | undefined> =>
      running.current ? undefined : (await mutateAsync(request)).outcome,
    cancel: () => running.current?.abort(),
  };
}
