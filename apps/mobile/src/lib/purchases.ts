// Achats via RevenueCat. L'app n'est jamais la source de vérité de l'abonnement (règle 4) :
// après un achat ou une restauration, elle relit `/v1/me`, alimenté par les webhooks signés
// de RevenueCat. Les clés SDK RevenueCat sont publiques (pas des secrets) et propres à chaque
// plateforme ; sans clé, l'écran VIP l'indique et ne propose aucun achat.
import { useEffect } from "react";
import { Platform } from "react-native";
import Purchases, { type PurchasesPackage } from "react-native-purchases";
import { reloadMe, useSessionStore } from "./session";

const KEYS = {
  ios: process.env.EXPO_PUBLIC_REVENUECAT_IOS_KEY,
  android: process.env.EXPO_PUBLIC_REVENUECAT_ANDROID_KEY,
};

// codes d'erreur RevenueCat (PURCHASES_ERROR_CODE) utilisés ici
const CANCELLED = "1";
const ALREADY_PURCHASED = "6";
const PAYMENT_PENDING = "20";

export const PLAN_TYPES = ["WEEKLY", "MONTHLY", "ANNUAL"] as const;
export type PlanType = (typeof PLAN_TYPES)[number];

export function revenueCatKey(): string | undefined {
  return Platform.OS === "ios" ? KEYS.ios : Platform.OS === "android" ? KEYS.android : undefined;
}

// un seul `configure` par lancement, puis `logIn` / `logOut` (recommandation RevenueCat)
let sdkReady = false;
let currentUser: string | null = null;

/** Configure le SDK pour ce compte (l'identifiant RevenueCat est l'id StatPulse, ADR 0008). */
export async function ensureConfigured(userId: string): Promise<boolean> {
  const apiKey = revenueCatKey();
  if (!apiKey) return false;
  if (!sdkReady) {
    Purchases.configure({ apiKey, appUserID: userId });
    sdkReady = true;
  } else if (currentUser !== userId) {
    await Purchases.logIn(userId);
  }
  currentUser = userId;
  return true;
}

export async function resetPurchasesUser() {
  if (!sdkReady || currentUser === null) return;
  currentUser = null;
  await Purchases.logOut().catch(() => undefined);
}

/**
 * Suit la session : SDK configuré dès qu'un compte est connu (les transactions terminées app
 * fermée partent ainsi vers RevenueCat au lancement), utilisateur oublié à la déconnexion.
 */
export function usePurchasesSync() {
  const userId = useSessionStore((s) => s.me?.id ?? null);
  const anonymous = useSessionStore((s) => s.status === "anonymous");
  useEffect(() => {
    if (userId) void ensureConfigured(userId).catch(() => undefined);
    else if (anonymous) void resetPurchasesUser();
  }, [userId, anonymous]);
}

export type Plan = { type: PlanType; pkg: PurchasesPackage; price: string };

/** Formules de l'offre courante, dans l'ordre hebdo / mensuel / annuel, prix du store. */
export async function loadPlans(): Promise<Plan[]> {
  const offerings = await Purchases.getOfferings();
  const packages = offerings.current?.availablePackages ?? [];
  return PLAN_TYPES.flatMap((type) => {
    const pkg = packages.find((p) => p.packageType === type);
    return pkg ? [{ type, pkg, price: pkg.product.priceString }] : [];
  });
}

/**
 * Relit les droits sur le serveur jusqu'à ce que le webhook RevenueCat soit passé
 * (quelques secondes en général). Renvoie le droit VIP tel que le serveur le voit.
 */
export async function waitForServerVip(attempts = 6, delayMs = 2000): Promise<boolean> {
  for (let i = 0; i < attempts; i += 1) {
    const me = await reloadMe().catch(() => null);
    if (me?.vip) return true;
    await new Promise((r) => setTimeout(r, delayMs));
  }
  return false;
}

export type PurchaseOutcome = "vip" | "pending" | "cancelled" | "error";

export async function purchase(plan: Plan): Promise<PurchaseOutcome> {
  try {
    await Purchases.purchasePackage(plan.pkg);
  } catch (e) {
    const err = e as { code?: string; userCancelled?: boolean | null };
    if (err.code === CANCELLED || err.userCancelled) return "cancelled";
    // paiement différé (« Demander l'autorisation ») : l'abonnement viendra plus tard
    if (err.code === PAYMENT_PENDING) return "pending";
    // déjà acheté sur ce compte store : le serveur peut déjà le savoir
    if (err.code === ALREADY_PURCHASED) return (await waitForServerVip(3)) ? "vip" : "error";
    return "error";
  }
  return (await waitForServerVip()) ? "vip" : "pending";
}

export type RestoreOutcome = "vip" | "pending" | "none" | "error";

export async function restore(): Promise<RestoreOutcome> {
  let foundInStore = false;
  try {
    const info = await Purchases.restorePurchases();
    // indication seulement (choix du message) : l'accès reste décidé par le serveur
    foundInStore = Object.keys(info?.entitlements?.active ?? {}).length > 0;
  } catch {
    return "error";
  }
  if (await waitForServerVip(3)) return "vip";
  return foundInStore ? "pending" : "none";
}
