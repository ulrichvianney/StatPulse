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

export default ({ config }: ConfigContext): ExpoConfig => {
  const v = variant();
  const suffix = SUFFIX[v];
  const baseId = process.env.APP_BUNDLE_ID || "app.statpulse.mobile";
  const id = `${baseId}${suffix.id}`;
  const projectId = process.env.EAS_PROJECT_ID || undefined;

  return {
    ...config,
    name: `${process.env.APP_NAME || "StatPulse"}${suffix.name}`,
    slug: config.slug ?? "statpulse",
    scheme: `${config.scheme ?? "statpulse"}${suffix.scheme}`,
    owner: process.env.EAS_OWNER || undefined,
    ios: {
      ...config.ios,
      bundleIdentifier: id,
      usesAppleSignIn: true,
      infoPlist: { ...config.ios?.infoPlist, ITSAppUsesNonExemptEncryption: false },
    },
    android: {
      ...config.android,
      package: id,
    },
    // projectId EAS : nécessaire aux jetons Expo Push (lu par src/lib/notifications.ts)
    extra: { ...config.extra, variant: v, ...(projectId ? { eas: { projectId } } : {}) },
    ...(projectId ? { updates: { url: `https://u.expo.dev/${projectId}` }, runtimeVersion: { policy: "appVersion" } } : {}),
  };
};
