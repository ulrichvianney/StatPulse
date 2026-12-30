// Faux SDK RevenueCat (#124), pour essayer achat, restauration et résiliation sans store ni
// compte RevenueCat : il parle au faux RevenueCat local (`python -m rehearsal_standins revenuecat`,
// dans tools/rehearsal-standins), qui envoie à l'API les mêmes webhooks que RevenueCat. Réservé à la
// variante `development` : `app.config.ts` refuse de construire une autre variante avec
// EXPO_PUBLIC_PURCHASES_STANDIN_URL, et l'app le vérifie aussi ici. Les droits restent décidés
// par le serveur (règle 4) : ce SDK ne fait que déclencher les webhooks.
import type { PurchasesPackage } from "react-native-purchases";
import { appVariant } from "./app-variant";

/** URL du faux RevenueCat, seulement en variante development (sinon : vrai SDK). */
export function standinUrl(): string | undefined {
  const url = process.env.EXPO_PUBLIC_PURCHASES_STANDIN_URL?.trim();
  return url && appVariant() === "development" ? url.replace(/\/+$/, "") : undefined;
}

type Entitlements = { entitlements: { active: Record<string, unknown> } };

/** Erreur au format du SDK (`code` de PURCHASES_ERROR_CODE, `userCancelled`). */
type SdkError = { code: string; userCancelled: boolean; message: string };

let appUserId: string | null = null;

async function call<T>(path: string, body?: object): Promise<T> {
  const base = standinUrl();
  if (!base) throw { code: "2", userCancelled: false, message: "faux RevenueCat non configuré" } satisfies SdkError;
  let response: Response;
  try {
    response = await fetch(`${base}${path}`, {
      method: body ? "POST" : "GET",
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw { code: "10", userCancelled: false, message: "faux RevenueCat injoignable" } satisfies SdkError;
  }
  const data = (await response.json().catch(() => ({}))) as { code?: string; message?: string };
  if (!response.ok) {
    const code = data.code ?? "2";
    throw { code, userCancelled: code === "1", message: data.message ?? "" } satisfies SdkError;
  }
  return data as T;
}

function signedIn(): string {
  if (!appUserId) throw { code: "2", userCancelled: false, message: "SDK non configuré" } satisfies SdkError;
  return appUserId;
}

/** Sous-ensemble du SDK utilisé par `purchases.ts`, mêmes formes de résultats et d'erreurs. */
export const standinSdk = {
  configure({ appUserID }: { apiKey: string; appUserID: string }) {
    appUserId = appUserID;
  },
  async logIn(id: string) {
    appUserId = id;
    return {};
  },
  async logOut() {
    appUserId = null;
    return {};
  },
  async getOfferings() {
    return call<{ current: { availablePackages: PurchasesPackage[] } | null }>("/v1/offerings");
  },
  async purchasePackage(pkg: PurchasesPackage) {
    return call<Entitlements>("/v1/purchase", { app_user_id: signedIn(), product_id: pkg.product.identifier });
  },
  async restorePurchases() {
    return call<Entitlements>("/v1/restore", { app_user_id: signedIn() });
  },
};
