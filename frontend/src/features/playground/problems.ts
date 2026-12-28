import type { Silence } from "@/api/client";
import type { ErrorCode } from "@/api/contract";

/** What the reader can do about each error. The message itself comes from the service. */
export const NEXT_STEPS: Record<ErrorCode, string> = {
  unauthorized:
    "The page never has a key. Set FRAUD_CONSOLE_API_KEY where the console runs, and start it again.",
  not_found: "The service does not have this address. Check that it is the prediction API.",
  method_not_allowed: "The service has another version of the contract.",
  request_incomplete: "Send it again. A prediction changes nothing, so this is safe.",
  history_conflict:
    "Use a time after the latest transaction of the card, and an id that the card does not have.",
  request_too_large: "Use shorter values.",
  invalid_request: "Correct the fields that the service refused.",
  caller_limit: "Wait before sending again.",
  internal_error: "Look for the request id in the logs of the service.",
  not_ready: "The model is loading or the service is stopping. Try again in a few seconds.",
  service_full: "Send it again in a moment.",
  connections_busy: "Send it again in a moment.",
  store_unavailable:
    "Check that Redis and Feast are running. Without the history there is no score.",
  prediction_late: "Send it again. The service gives up after its own time limit.",
};

export const SILENCES: Record<Silence["kind"], { title: string; message: string }> = {
  cancelled: {
    title: "The request was cancelled",
    message: "You stopped waiting, so the answer is not known. A prediction changes nothing.",
  },
  timeout: {
    title: "There was no answer in time",
    message: "The browser waited 10 seconds and stopped. You can send it again.",
  },
  unreachable: {
    title: "The service could not be reached",
    message: "Start the prediction API on this machine, and send the transaction again.",
  },
  unreadable: {
    title: "The answer does not follow the contract",
    message: "Something answered, but not as the prediction API does, so none of it is shown.",
  },
};
