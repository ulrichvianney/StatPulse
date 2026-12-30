// Profils EAS (eas.json) et configuration dynamique (app.config.ts) : variante, environnement EAS,
// version de pnpm, identifiants et schémas cohérents, couleurs de fond natives (app.json) égales au
// fond du thème. Une erreur ici ne se verrait qu'au build, sur les serveurs EAS. eas.json est lu
// tel quel : pas d'`extends` entre profils.
import { colors } from "@statpulse/ui-tokens";
import type { ExpoConfig } from "expo/config";

import appConfig from "../app.config";
import app from "../app.json";
import eas from "../eas.json";
import root from "../../../package.json";

type Profile = {
  developmentClient?: boolean;
  distribution?: string;
  environment?: string;
  pnpm?: string;
  env?: { APP_VARIANT?: string };
  ios?: { simulator?: boolean };
};

const profiles: Record<string, Profile> = eas.build;

/** Variante de l'app (et environnement EAS du même nom) attendue pour chaque profil. */
const VARIANT: Record<string, string> = {
  development: "development",
  "development-device": "development",
  preview: "preview",
  production: "production",
};

/** Variables lues par app.config.ts : vidées avant chaque résolution, rétablies ensuite. */
const KEYS = [
  "APP_VARIANT",
  "APP_BUNDLE_ID",
  "APP_NAME",
  "EAS_PROJECT_ID",
  "EAS_OWNER",
  "EXPO_PUBLIC_API_URL",
  "GOOGLE_SERVICES_JSON",
  "EXPO_PUBLIC_PURCHASES_STANDIN_URL",
];

/** Configuration résolue comme sur EAS : `env` du profil, plus les variables de l'environnement EAS. */
function resolve(profile: string, variables: Record<string, string> = {}): ExpoConfig {
  const saved = KEYS.map((key) => [key, process.env[key]] as const);
  for (const key of KEYS) delete process.env[key];
  Object.assign(process.env, profiles[profile].env, variables);
  try {
    return appConfig({
      config: app.expo as unknown as ExpoConfig,
      projectRoot: ".",
      staticConfigPath: null,
      packageJsonPath: null,
    });
  } finally {
    for (const [key, value] of saved) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
}

type Background = { backgroundColor?: string };
type PlatformSplash = Background & { dark?: Background; tabletBackgroundColor?: string };
type SplashOptions = Background & { android?: PlatformSplash; ios?: PlatformSplash; dark?: Background };

/** Couleurs de fond natives : celles qui doivent exister, et les surcharges éventuelles. */
function backgrounds(config: ExpoConfig) {
  const plugins: unknown[] = config.plugins ?? [];
  const splash = plugins.find(
    (plugin): plugin is [string, SplashOptions | undefined] =>
      Array.isArray(plugin) && plugin[0] === "expo-splash-screen",
  );
  const options = splash?.[1];
  const lower = (color: string | undefined) => color?.toLowerCase();
  return {
    required: {
      root: lower(config.backgroundColor),
      splash: lower(options?.backgroundColor),
      adaptiveIcon: lower(config.android?.adaptiveIcon?.backgroundColor),
    },
    overrides: [
      config.ios?.backgroundColor,
      config.android?.backgroundColor,
      options?.ios?.backgroundColor,
      options?.ios?.dark?.backgroundColor,
      options?.ios?.tabletBackgroundColor,
      options?.android?.backgroundColor,
      options?.android?.dark?.backgroundColor,
      options?.dark?.backgroundColor,
    ].flatMap((color) => (color === undefined ? [] : [color.toLowerCase()])),
  };
}

describe("couleurs de fond natives", () => {
  it("peignent la vue racine, l'écran de démarrage et l'icône adaptative avec le fond du thème", () => {
    const store = { APP_BUNDLE_ID: "org.example.app", EXPO_PUBLIC_API_URL: "https://api.example.org" };
    for (const name of Object.keys(profiles)) {
      const { required, overrides } = backgrounds(resolve(name, store));
      const background = colors.background;
      expect({ name, ...required }).toEqual({ name, root: background, splash: background, adaptiveIcon: background });
      expect(overrides).toEqual(overrides.map(() => background));
    }
  });
});

describe("eas.json", () => {
  it("lie chaque profil à la variante et à l'environnement EAS attendus", () => {
    expect(Object.keys(profiles).sort()).toEqual(Object.keys(VARIANT).sort());
    for (const [name, profile] of Object.entries(profiles)) {
      expect({ name, variant: profile.env?.APP_VARIANT, environment: profile.environment }).toEqual({
        name,
        variant: VARIANT[name],
        environment: VARIANT[name],
      });
    }
  });

  it("installe sur EAS la version de pnpm du dépôt", () => {
    const version = root.packageManager.replace(/^pnpm@/, "").split("+")[0];
    for (const profile of Object.values(profiles)) expect(profile.pnpm).toBe(version);
  });

  it("construit le client iPhone pour un appareil, pas pour le simulateur", () => {
    for (const name of ["development", "development-device"]) {
      expect(profiles[name]).toMatchObject({ developmentClient: true, distribution: "internal" });
    }
    expect(profiles["development-device"].ios?.simulator).toBe(false);
    expect(profiles.development.ios?.simulator).toBe(true);
  });
});

describe("app.config.ts selon le profil", () => {
  it("suffixe l'identifiant, le nom et le schéma des clients de développement", () => {
    for (const name of ["development", "development-device"]) {
      expect(resolve(name)).toMatchObject({
        name: "StatPulse (dev)",
        scheme: "statpulse-dev",
        ios: { bundleIdentifier: "app.statpulseafro.mobile.dev" },
        android: { package: "app.statpulseafro.mobile.dev" },
        extra: { variant: "development" },
      });
      // identifiant de base déclaré dans l'environnement EAS
      const declared = resolve(name, { APP_BUNDLE_ID: "org.example.app" });
      expect(declared.ios?.bundleIdentifier).toBe("org.example.app.dev");
    }
  });

  it("lit le projectId EAS et, hors du dépôt, le google-services.json de Firebase", () => {
    const config = resolve("development");
    expect(config.extra?.eas?.projectId).toMatch(/^[0-9a-f-]{36}$/);
    expect(config.android?.googleServicesFile).toBeUndefined();
    const firebase = resolve("development", { GOOGLE_SERVICES_JSON: "C:/hors-depot/google-services.json" });
    expect(firebase.android?.googleServicesFile).toBe("C:/hors-depot/google-services.json");
    // rien de calculé par app.config.ts dans app.json (eas init en ajoute)
    expect(Object.keys(app.expo.extra ?? {})).toEqual(["eas"]);
  });

  it("exige une API en HTTPS hors développement", () => {
    for (const name of ["preview", "production"]) {
      expect(() => resolve(name)).toThrow("https://");
      expect(() => resolve(name, { EXPO_PUBLIC_API_URL: "http://192.168.1.20:8000" })).toThrow("https://");
    }
    const store = { APP_BUNDLE_ID: "org.example.app", EXPO_PUBLIC_API_URL: "https://api.example.org" };
    expect(resolve("preview", store)).toMatchObject({
      name: "StatPulse (preview)",
      scheme: "statpulse-preview",
      ios: { bundleIdentifier: "org.example.app.preview" },
    });
    expect(resolve("production", store)).toMatchObject({
      name: "StatPulse",
      scheme: "statpulse",
      ios: { bundleIdentifier: "org.example.app" },
      android: { package: "org.example.app" },
    });
  });

  it("réserve le faux RevenueCat à la variante development", () => {
    const standin = { EXPO_PUBLIC_PURCHASES_STANDIN_URL: "http://10.0.2.2:8092" };
    expect(resolve("development", standin).extra).toMatchObject({ variant: "development" });
    const https = { EXPO_PUBLIC_API_URL: "https://api.example.org" };
    for (const name of ["preview", "production"]) {
      expect(() => resolve(name, { ...https, ...standin })).toThrow("EXPO_PUBLIC_PURCHASES_STANDIN_URL");
    }
  });

  it("hors développement : HTTPS seul sur iOS et APNs de production", () => {
    const notifications = (config: ExpoConfig) =>
      (config.plugins ?? []).find((p) => (Array.isArray(p) ? p[0] : p) === "expo-notifications");
    const dev = resolve("development");
    expect(dev.ios?.infoPlist?.NSAppTransportSecurity).toBeUndefined();
    expect(notifications(dev)).toBe("expo-notifications");
    for (const profile of ["preview", "production"]) {
      const config = resolve(profile, { EXPO_PUBLIC_API_URL: "https://api.example.org" });
      expect(config.ios?.infoPlist?.NSAppTransportSecurity).toEqual({ NSAllowsArbitraryLoads: false });
      expect(config.ios?.infoPlist?.ITSAppUsesNonExemptEncryption).toBe(false);
      expect(notifications(config)).toEqual(["expo-notifications", { mode: "production" }]);
    }
  });
});
