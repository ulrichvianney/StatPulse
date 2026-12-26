"use client";
// Client typé du back-office (généré depuis l'OpenAPI, règle 7), via le relais /admin/api du
// site : le cookie de session part tout seul (même origine), le jeton CSRF est ajouté à chaque
// modification ; un 401 ramène à l'écran de connexion.
import { createApiClient } from "@statpulse/api-client";
import { useAdmin } from "@/stores/admin";

export const adminApi = createApiClient(typeof window === "undefined" ? "http://localhost/admin/api" : `${window.location.origin}/admin/api`);

adminApi.use({
  onRequest({ request }) {
    const me = useAdmin.getState().me;
    if (request.method !== "GET" && me) request.headers.set("X-CSRF-Token", me.csrf_token);
    return request;
  },
  onResponse({ response }) {
    if (response.status === 401) useAdmin.getState().setMe(null);
    return response;
  },
});

/** Message d'erreur lisible depuis la réponse de l'API (`detail` FastAPI). */
export function errorText(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "detail" in error) {
    const detail = (error as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => (d && typeof d === "object" && "msg" in d ? String(d.msg) : "")).filter(Boolean).join(" ; ");
  }
  return fallback;
}
