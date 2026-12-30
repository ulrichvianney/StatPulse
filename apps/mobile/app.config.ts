// Configuration dynamique : complète `app.json` (statique) avec ce qui dépend de l'environnement.
// Identifiants, nom et schéma viennent des variables ci-dessous (voir `.env.example`) ; aucune
// valeur secrète ici : tout ce qui est lu est public ou propre au build.
//
// APP_VARIANT = development | preview | production (par défaut : development)
//   development et preview ont un identifiant suffixé pour coexister avec l'app du store.
import type { ConfigContext, ExpoConfig } from "expo/config";

type Variant = "development" | "preview" | "production";

const VARIANTS: readonly Variant[] = ["development", "preview", "production"];

function variant(): Variant {
  const value = process.env.APP_VARIANT;
  return VARIANTS.includes(value as Variant) ? (value as Variant) : "development";
}

const SUFFIX: Record<Variant, { id: string; name: string; scheme: string }> = {
  development: { id: ".dev", name: " (dev)", scheme: "-dev" },
  preview: { id: ".preview", name: " (preview)", scheme: "-preview" },
  production: { id: "", name: "", scheme: "" },
};

// Identifiant définitif (validé le 30/12/2026, docs/mobile-build.md) : il ne change plus une fois
// l'app Firebase et la fiche App Store Connect créées. APP_BUNDLE_ID ne sert qu'aux essais.
const DEFAULT_BUNDLE_ID = "app.statpulseafro.mobile";

/** Hors développement, l'URL de l'API doit être fournie et en HTTPS (Android bloque le HTTP en clair). */
function checkApiUrl(v: Variant) {
  if (v === "development") return;
  const url = process.env.EXPO_PUBLIC_API_URL ?? "";
  if (!url.startsWith("https://")) {
    throw new Error(`EXPO_PUBLIC_API_URL doit être une URL https:// pour la variante ${v} (reçu : "${url}").`);
  }
}

/** Le faux RevenueCat (purchases-standin.ts) ne sort jamais de la variante development. */
function checkPurchasesStandin(v: Variant) {
  if (v !== "development" && process.env.EXPO_PUBLIC_PURCHASES_STANDIN_URL) {
    throw new Error(`EXPO_PUBLIC_PURCHASES_STANDIN_URL est réservée à la variante development (variante : ${v}).`);
  }
}

/** Hors développement, notifications par l'APNs de production : distribution interne (ad hoc) et
 * App Store signent avec ce seul environnement. Le client de développement garde celui de dev. */
function notificationsPlugin(plugins: ExpoConfig["plugins"], v: Variant): ExpoConfig["plugins"] {
  if (v === "development") return plugins;
  return (plugins ?? []).map((plugin) => {
    const name = Array.isArray(plugin) ? plugin[0] : plugin;
    if (name !== "expo-notifications") return plugin;
    const options = Array.isArray(plugin) ? (plugin[1] as object | undefined) : undefined;
    return ["expo-notifications", { ...options, mode: "production" }];
  });
}

export default ({ config }: ConfigContext): ExpoConfig => {
  const v = variant();
  checkApiUrl(v);
  checkPurchasesStandin(v);
  const suffix = SUFFIX[v];
  const baseId = process.env.APP_BUNDLE_ID || DEFAULT_BUNDLE_ID;
  const id = `${baseId}${suffix.id}`;
  // projectId et owner sont publics : variable d'environnement, sinon valeur écrite dans app.json
  const extraEas = (config.extra?.eas ?? {}) as { projectId?: string };
  const projectId = process.env.EAS_PROJECT_ID || extraEas.projectId || undefined;

  return {
    ...config,
    name: `${process.env.APP_NAME || "StatPulse"}${suffix.name}`,
    slug: config.slug ?? "statpulse",
    scheme: `${config.scheme ?? "statpulse"}${suffix.scheme}`,
    owner: process.env.EAS_OWNER || config.owner || undefined,
    plugins: notificationsPlugin(config.plugins, v),
    ios: {
      ...config.ios,
      bundleIdentifier: id,
      usesAppleSignIn: true,
      infoPlist: {
        ...config.ios?.infoPlist,
        ITSAppUsesNonExemptEncryption: false,
        // hors développement, HTTPS seulement : aucune exception ATS (Metro n'existe qu'en dev)
        ...(v === "development" ? {} : { NSAppTransportSecurity: { NSAllowsArbitraryLoads: false } }),
      },
    },
    android: {
      ...config.android,
      package: id,
      // google-services.json de Firebase (FCM, notifications), toujours hors du dépôt : chemin
      // local, ou variable « fichier » d'EAS ; absent, la build se fait sans FCM
      ...(process.env.GOOGLE_SERVICES_JSON ? { googleServicesFile: process.env.GOOGLE_SERVICES_JSON } : {}),
    },
    // projectId EAS : nécessaire aux jetons Expo Push (getExpoPushTokenAsync) et à EAS Build
    // (pas de mises à jour OTA : expo-updates n'est pas installé)
    extra: { ...config.extra, variant: v, ...(projectId ? { eas: { projectId } } : {}) },
  };
};
