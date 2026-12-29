import { config, locales } from "zod/mini";

// Zod compiles its checks unless this is set before they are made, and the policy of the page refuses it.
// The small build of Zod has no messages of its own, and the reason of a damaged file needs them.
config({ ...locales.en(), jitless: true });
