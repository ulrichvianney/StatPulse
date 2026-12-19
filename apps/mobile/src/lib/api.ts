import { createApiClient } from "@statpulse/api-client";

// URL publique de l'API (non secrète). Aucun secret n'existe dans l'app mobile.
export const API_URL = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000";

export const api = createApiClient(API_URL);
