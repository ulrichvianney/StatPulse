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

// Le serveur révoque toute la famille de jetons si un jeton de rafraîchissement est réutilisé :
// plusieurs 401 simultanés ne déclenchent qu'un seul renouvellement (« single flight »).
let refreshing: Promise<string | null> | null = null;
export function refreshOnce(): Promise<string | null> {
  refreshing ??= tokens.refresh().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

/** Routes d'authentification : jamais de jeton d'accès, jamais de renouvellement (pas de boucle). */
const isAuthRoute = (url: string) => new URL(url).pathname.startsWith("/v1/auth/");

async function rememberMeta(response: Response) {
  // mémorise le mode et l'heure de l'application (bandeau démo, jour affiché)
  if (!response.ok || !response.headers.get("content-type")?.includes("application/json")) return;
  try {
    const body = await response.clone().json();
    if (body?.meta?.mode) useMetaStore.getState().setMeta(body.meta);
  } catch {
    // corps illisible : rien à mémoriser
  }
}

// `fetch` résolu à chaque appel (et non capturé au chargement) : remplaçable dans les tests
export const api = createApiClient(API_URL, (request) => globalThis.fetch(request));

api.use({
  onRequest({ request }) {
    if (isAuthRoute(request.url)) return request;
    const token = tokens.access();
    if (token && !request.headers.has("Authorization")) {
      request.headers.set("Authorization", `Bearer ${token}`);
    }
    return request;
  },
  async onResponse({ request, response }) {
    // jeton expiré : un seul renouvellement ; une lecture est rejouée, une écriture sera
    // relancée par l'appelant (son corps est déjà consommé)
    if (response.status === 401 && request.headers.has("Authorization") && !isAuthRoute(request.url)) {
      const fresh = await refreshOnce();
      if (fresh && request.method === "GET") {
        const retry = new Request(request, { headers: new Headers(request.headers) });
        retry.headers.set("Authorization", `Bearer ${fresh}`);
        const replayed = await fetch(retry);
        await rememberMeta(replayed);
        return replayed;
      }
    }
    await rememberMeta(response);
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
