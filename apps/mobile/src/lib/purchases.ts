// Achats via RevenueCat. L'app n'est jamais la source de vérité de l'abonnement (règle 4) :
// après un achat ou une restauration, elle relit `/v1/me`, alimenté par les webhooks signés
// de RevenueCat. Les clés SDK RevenueCat sont publiques (pas des secrets) et propres à chaque
// plateforme ; sans clé, l'écran VIP l'indique et ne propose aucun achat.
import { Platform } from "react-native";
import Purchases, { type PurchasesPackage } from "react-native-purchases";
import { reloadMe } from "./session";

const KEYS = {
  ios: process.env.EXPO_PUBLIC_REVENUECAT_IOS_KEY,
  android: process.env.EXPO_PUBLIC_REVENUECAT_ANDROID_KEY,
};

export const PLAN_TYPES = ["WEEKLY", "MONTHLY", "ANNUAL"] as const;
export type PlanType = (typeof PLAN_TYPES)[number];

export function revenueCatKey(): string | undefined {
  return Platform.OS === "ios" ? KEYS.ios : Platform.OS === "android" ? KEYS.android : undefined;
}

let configuredFor: string | null = null;

/** Configure le SDK pour ce compte (l'identifiant RevenueCat est l'id StatPulse, ADR 0008). */
export async function ensureConfigured(userId: string): Promise<boolean> {
  const apiKey = revenueCatKey();
  if (!apiKey) return false;
  if (configuredFor === null) {
    Purchases.configure({ apiKey, appUserID: userId });
  } else if (configuredFor !== userId) {
    await Purchases.logIn(userId);
  }
  configuredFor = userId;
  return true;
}

export async function resetPurchasesUser() {
  if (configuredFor === null) return;
  await Purchases.logOut().catch(() => undefined);
  configuredFor = null;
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
    return (e as { userCancelled?: boolean }).userCancelled ? "cancelled" : "error";
  }
  return (await waitForServerVip()) ? "vip" : "pending";
}

export async function restore(): Promise<"vip" | "none" | "error"> {
  try {
    await Purchases.restorePurchases();
  } catch {
    return "error";
  }
  return (await waitForServerVip(3)) ? "vip" : "none";
}
