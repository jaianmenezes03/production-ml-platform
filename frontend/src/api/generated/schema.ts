export interface paths {
  "/healthz": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Healthz
     * @description The process answers. It says nothing about the model.
     */
    get: operations["healthz_healthz_get"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/readyz": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Readyz
     * @description The model is loaded and warm, and no stop began. The store is not part of it.
     */
    get: operations["readyz_readyz_get"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/v1/model": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    /**
     * Model
     * @description The model and the thresholds that this process loaded. It does not use the store.
     */
    get: operations["model_v1_model_get"];
    put?: never;
    post?: never;
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
  "/v1/predictions": {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    get?: never;
    put?: never;
    /**
     * Predict
     * @description Score one transaction with the history of its card, which does not change.
     */
    post: operations["predict_v1_predictions_post"];
    delete?: never;
    options?: never;
    head?: never;
    patch?: never;
    trace?: never;
  };
}
export type webhooks = Record<string, never>;
export interface components {
  schemas: {
    /**
     * Decision
     * @enum {string}
     */
    Decision: "approve" | "review" | "decline";
    /** ErrorAnswer */
    ErrorAnswer: {
      code: components["schemas"]["ErrorCode"];
      /** Message */
      message: string;
      /** Request Id */
      request_id: string;
      /**
       * Fields
       * @description Only for invalid_request
       */
      fields: components["schemas"]["FieldProblem"][];
    };
    /**
     * ErrorCode
     * @description The status is for any client, and the code says the exact cause.
     * @enum {string}
     */
    ErrorCode:
      | "unauthorized"
      | "not_found"
      | "method_not_allowed"
      | "request_incomplete"
      | "history_conflict"
      | "request_too_large"
      | "invalid_request"
      | "caller_limit"
      | "internal_error"
      | "not_ready"
      | "service_full"
      | "connections_busy"
      | "store_unavailable"
      | "prediction_late";
    /** FieldProblem */
    FieldProblem: {
      /**
       * Field
       * @description Null when it is not about one known field
       */
      field: string | null;
      /**
       * Problem
       * @description A code, such as missing or greater_than
       */
      problem: string;
    };
    /** ModelAnswer */
    ModelAnswer: {
      model: components["schemas"]["ServedModel"];
      thresholds: components["schemas"]["Thresholds"];
    };
    /** PredictionAnswer */
    PredictionAnswer: {
      /** Request Id */
      request_id: string;
      /**
       * Score
       * @description Probability of fraud, on simulated data
       */
      score: number;
      decision: components["schemas"]["Decision"];
      thresholds: components["schemas"]["Thresholds"];
      model: components["schemas"]["ServedModel"];
      /**
       * Card Known
       * @description False when the card has no history, as a new card
       */
      card_known: boolean;
      /**
       * Latest Known Transaction
       * @description Time without time zone. An old one can mean that the history is behind
       */
      latest_known_transaction: string | null;
    };
    /** ServedModel */
    ServedModel: {
      /** Name */
      name: string;
      /** Version */
      version: number;
      /** Digest */
      digest: string;
    };
    /**
     * Thresholds
     * @description A score equal to a threshold gets the stricter decision.
     */
    Thresholds: {
      /**
       * Review
       * @description Null when this decision is off
       */
      review: number | null;
      /**
       * Decline
       * @description Null when this decision is off
       */
      decline: number | null;
    };
  };
  responses: never;
  parameters: never;
  requestBodies: never;
  headers: never;
  pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
  healthz_healthz_get: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: Record<string, unknown>;
        content: {
          "application/json": Record<string, string>;
        };
      };
      /** @description Codes: internal_error */
      500: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
    };
  };
  readyz_readyz_get: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: Record<string, unknown>;
        content: {
          "application/json": Record<string, string>;
        };
      };
      /** @description Codes: internal_error */
      500: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: not_ready */
      503: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
    };
  };
  model_v1_model_get: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody?: never;
    responses: {
      /** @description Successful Response */
      200: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ModelAnswer"];
        };
      };
      /** @description Codes: unauthorized */
      401: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: caller_limit */
      429: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: internal_error */
      500: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: not_ready */
      503: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
    };
  };
  predict_v1_predictions_post: {
    parameters: {
      query?: never;
      header?: never;
      path?: never;
      cookie?: never;
    };
    requestBody: {
      content: {
        "application/json": {
          /** Transaction Id */
          transaction_id: string;
          /** Card Id */
          card_id: number;
          /**
           * Time
           * @description Without time zone, as in the training data
           * @example 2020-07-01T12:30:00
           */
          time: string;
          /** Amount */
          amount: number;
          /**
           * Category
           * @enum {string}
           */
          category:
            | "entertainment"
            | "food_dining"
            | "gas_transport"
            | "grocery_net"
            | "grocery_pos"
            | "health_fitness"
            | "home"
            | "kids_pets"
            | "misc_net"
            | "misc_pos"
            | "personal_care"
            | "shopping_net"
            | "shopping_pos"
            | "travel";
          /** Latitude */
          latitude: number;
          /** Longitude */
          longitude: number;
          /** Merchant Latitude */
          merchant_latitude: number;
          /** Merchant Longitude */
          merchant_longitude: number;
        };
      };
    };
    responses: {
      /** @description Successful Response */
      200: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["PredictionAnswer"];
        };
      };
      /** @description Codes: unauthorized */
      401: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: request_incomplete */
      408: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: history_conflict */
      409: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: request_too_large */
      413: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: invalid_request */
      422: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: caller_limit */
      429: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: internal_error */
      500: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
      /** @description Codes: not_ready, service_full, connections_busy, store_unavailable, prediction_late */
      503: {
        headers: Record<string, unknown>;
        content: {
          "application/json": components["schemas"]["ErrorAnswer"];
        };
      };
    };
  };
}
