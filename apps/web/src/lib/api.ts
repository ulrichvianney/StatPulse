import { createApiClient } from "@statpulse/api-client";

/** URL de l'API côté serveur (variable non secrète). */
export const API_URL = process.env.API_URL ?? "http://localhost:8000";

export const api = createApiClient(API_URL);
