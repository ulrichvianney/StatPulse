// Configuration iOS de la variante production, résolue par `expo config --type introspect` (les
// plugins appliqués, comme au prebuild) : ce qu'Apple contrôle à la soumission.
import { Findings } from "./findings.ts";

export const BUNDLE_ID = "app.statpulseafro.mobile";

/** Texte d'autorisation → bibliothèque qui l'exige ; `dev` : ajouté par le client de développement. */
const USAGE: Record<string, { library: string; dev?: boolean }> = {
  NSPhotoLibraryUsageDescription: { library: "expo-image-picker" },
  NSCameraUsageDescription: { library: "expo-image-picker" },
  NSMicrophoneUsageDescription: { library: "expo-image-picker" },
  NSFaceIDUsageDescription: { library: "expo-secure-store" },
  NSLocalNetworkUsageDescription: { library: "expo-dev-client", dev: true },
};
/** Autorisations contraires aux déclarations (pas de suivi publicitaire, pas de GPS). */
const REFUSED = /^(NSUserTrackingUsageDescription|NSLocation\w*UsageDescription|NSContactsUsageDescription|NSCalendarsUsageDescription)$/;

export type Introspect = {
  ios?: {
    bundleIdentifier?: string;
    infoPlist?: Record<string, unknown>;
    entitlements?: Record<string, unknown>;
  };
};

export function checkIos(
  config: Introspect,
  dependencies: readonly string[],
  locales: { fr: Record<string, string>; en: Record<string, string> },
): Findings {
  const f = new Findings("iOS (variante production)");
  const ios = config.ios ?? {};
  const plist = ios.infoPlist ?? {};
  const entitlements = ios.entitlements ?? {};

  f.check(ios.bundleIdentifier === BUNDLE_ID, `identifiant ${ios.bundleIdentifier ?? "absent"} (attendu ${BUNDLE_ID})`);
  f.check(plist.ITSAppUsesNonExemptEncryption === false, "chiffrement à l'export : ITSAppUsesNonExemptEncryption = false");
  const ats = (plist.NSAppTransportSecurity ?? {}) as Record<string, unknown>;
  f.check(
    ats.NSAllowsArbitraryLoads === false && !ats.NSExceptionDomains && !ats.NSAllowsLocalNetworking,
    "HTTPS seulement (App Transport Security sans exception)",
  );
  f.check(
    Array.isArray(entitlements["com.apple.developer.applesignin"]),
    "Sign in with Apple déclaré (guideline 4.8 : l'app propose aussi Google)",
  );
  f.check(entitlements["aps-environment"] === "production", `notifications : APNs ${String(entitlements["aps-environment"])}`);

  for (const [key, value] of Object.entries(plist)) {
    if (REFUSED.test(key)) {
      f.error(`${key} présent : contraire aux déclarations (aucun suivi, aucune localisation)`);
      continue;
    }
    if (!/^NS\w+UsageDescription$/.test(key)) continue;
    const usage = USAGE[key];
    if (!usage) {
      f.error(`${key} : texte d'autorisation sans bibliothèque connue qui l'exige`);
      continue;
    }
    if (!dependencies.includes(usage.library)) {
      f.error(`${key} : ${usage.library} n'est pas une dépendance de l'app, texte en trop`);
      continue;
    }
    if (usage.dev) {
      f.warn(
        `${key} (« ${String(value)} ») : ajouté par ${usage.library} à toutes les variantes ; vérifier dans l'archive de production (rapport de confidentialité, demande jamais affichée) qu'Apple ne le relève pas`,
      );
      continue;
    }
    const missing = (["fr", "en"] as const).filter((lang) => !locales[lang][key]);
    f.check(
      missing.length === 0,
      `${key} (${usage.library}) traduit en français et en anglais${missing.length ? ` : manque ${missing.join(", ")}` : ""}`,
    );
  }
  for (const lang of ["fr", "en"] as const) {
    for (const key of Object.keys(locales[lang])) {
      if (!(key in plist)) f.error(`locales/${lang}.json traduit ${key}, absent de la configuration : texte en trop`);
    }
  }
  return f;
}
