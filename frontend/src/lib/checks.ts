import { config } from "zod";

// Zod compiles its checks unless this is set before they are made, and the policy of the page refuses it.
config({ jitless: true });
