import { createApiClient, type components } from "@statpulse/api-client";
import { useMetaStore } from "@/stores/meta";

// URL publique de l'API (non secrète). Aucun secret n'existe dans l'app mobile.
export const API_URL = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000";

export type Schemas = components["schemas"];

/** Fournit le jeton d'accès courant (branché par le module de session). */
type TokenSource = { access: () => string | null; refresh: () => Promise<string | null> };
let tokens: TokenSource = { access: () => null, refresh: async () => null };
export function setTokenSource(source: TokenSource) {
  tokens = source;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export const api = createApiClient(API_URL);

api.use({
  onRequest({ request }) {
    const token = tokens.access();
    if (token && !request.headers.has("Authorization")) {
      request.headers.set("Authorization", `Bearer ${token}`);
    }
    return request;
  },
  async onResponse({ request, response }) {
    // jeton expiré : un seul renouvellement ; une lecture est rejouée, une écriture sera
    // relancée par l'appelant (son corps est déjà consommé)
    if (response.status === 401 && request.headers.has("Authorization")) {
      const fresh = await tokens.refresh();
      if (fresh && request.method === "GET") {
        const retry = new Request(request, { headers: new Headers(request.headers) });
        retry.headers.set("Authorization", `Bearer ${fresh}`);
        return fetch(retry);
      }
    }
    // mémorise le mode et l'heure de l'application (bandeau démo)
    if (response.ok && response.headers.get("content-type")?.includes("application/json")) {
      try {
        const body = await response.clone().json();
        if (body?.meta?.mode) useMetaStore.getState().setMeta(body.meta);
      } catch {
        // corps illisible : rien à mémoriser
      }
    }
    return response;
  },
});

/** Résultat d'un appel openapi-fetch : données, ou erreur typée (pour TanStack Query). */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.data !== undefined) return result.data;
  const detail = (result.error as { detail?: unknown } | undefined)?.detail;
  throw new ApiError(
    result.response.status,
    typeof detail === "string" ? detail : `HTTP ${result.response.status}`,
  );
}
