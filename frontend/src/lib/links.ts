const REPOSITORY = "https://github.com/jaianmenezes03/production-ml-platform";

export const MODEL_CARD_URL = `${REPOSITORY}/blob/main/docs/model-card.md`;
export const ROADMAP_URL = `${REPOSITORY}/blob/main/docs/ROADMAP.md`;
export const PROMOTION_RULES_URL = `${REPOSITORY}/blob/main/docs/adr/012-model-promotion.md`;

export const commitUrl = (commit: string): string => `${REPOSITORY}/commit/${commit}`;
