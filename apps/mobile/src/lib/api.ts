import { createApiClient, type components } from "@statpulse/api-client";
import { useMetaStore } from "@/stores/meta";

// URL publique de l'API (non secrète). Aucun secret n'existe dans l'app mobile.
export const API_URL = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000";

export type Schemas = components["schemas"];

/**
 * Fournit le jeton d'accès courant (branché par le module de session). `access` attend un
 * renouvellement si le jeton est expiré ou absent : aucune écriture ne part avec un jeton périmé.
 */
type TokenSource = { access: () => Promise<string | null>; refresh: () => Promise<string | null> };
let tokens: TokenSource = { access: async () => null, refresh: async () => null };
export function setTokenSource(source: TokenSource) {
  tokens = source;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** `detail.code` quand l'API répond par un objet (ex. `country_not_available`). */
    readonly code?: string,
  ) {
    super(message);
  }
}

/** Erreur typée d'une réponse en échec : `detail` texte, ou objet `{ code, message }`. */
export function apiError(status: number, error: unknown): ApiError {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return new ApiError(status, detail);
  const object = detail && typeof detail === "object" ? (detail as { code?: unknown; message?: unknown }) : {};
  const message = typeof object.message === "string" ? object.message : `HTTP ${status}`;
  return new ApiError(status, message, typeof object.code === "string" ? object.code : undefined);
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

// au-delà, une requête est abandonnée : l'écran passe à « Réessayer » au lieu de charger sans fin
export const REQUEST_TIMEOUT_MS = 15_000;
// une écriture abandonnée a pu aboutir côté serveur : on lui laisse plus de temps
export const WRITE_TIMEOUT_MS = 30_000;
// renouvellement du jeton : l'abandonner après rotation côté serveur ferait renvoyer l'ancien
// jeton, vu comme une réutilisation (famille révoquée, déconnexion) ; délai large
export const REFRESH_TIMEOUT_MS = 60_000;

export function timeoutFor(request: Request): number {
  if (new URL(request.url).pathname === "/v1/auth/refresh") return REFRESH_TIMEOUT_MS;
  return request.method === "GET" ? REQUEST_TIMEOUT_MS : WRITE_TIMEOUT_MS;
}

async function fetchWithTimeout(request: Request): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutFor(request));
  try {
    return await globalThis.fetch(new Request(request, { signal: controller.signal }));
  } finally {
    clearTimeout(timer);
  }
}

// `fetch` résolu à chaque appel (et non capturé au chargement) : remplaçable dans les tests
export const api = createApiClient(API_URL, fetchWithTimeout);

api.use({
  async onRequest({ request }) {
    if (isAuthRoute(request.url)) return request;
    const token = await tokens.access();
    if (token && !request.headers.has("Authorization")) {
      request.headers.set("Authorization", `Bearer ${token}`);
    }
    return request;
  },
  async onResponse({ request, response }) {
    // jeton refusé malgré le renouvellement préalable (révoqué, horloge décalée) : un seul
    // renouvellement ; une lecture est rejouée, une écriture sera relancée par l'appelant
    if (response.status === 401 && request.headers.has("Authorization") && !isAuthRoute(request.url)) {
      const fresh = await refreshOnce();
      if (fresh && request.method === "GET") {
        const retry = new Request(request, { headers: new Headers(request.headers) });
        retry.headers.set("Authorization", `Bearer ${fresh}`);
        const replayed = await fetchWithTimeout(retry);
        await rememberMeta(replayed);
        return asResponse(replayed);
      }
    }
    await rememberMeta(response);
    // réponse inchangée : ne rien renvoyer (openapi-fetch exige sinon une instance du
    // `Response` global, ce que n'est pas la réponse du `fetch` d'Expo sur appareil)
    return undefined;
  },
});

/** Réponse rejouée, recopiée en `Response` global si le `fetch` natif renvoie un autre type. */
async function asResponse(response: Response): Promise<Response> {
  if ((response as unknown) instanceof Response) return response;
  const native: Response = response;
  return new Response(await native.text(), {
    status: native.status,
    statusText: native.statusText,
    headers: native.headers,
  });
}

/** Résultat d'un appel openapi-fetch : données, ou erreur typée (pour TanStack Query). */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.data !== undefined) return result.data;
  throw apiError(result.response.status, result.error);
}
