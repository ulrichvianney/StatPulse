// Profils EAS (eas.json) et configuration dynamique (app.config.ts) : variante, environnement EAS,
// version de pnpm, identifiants et schémas cohérents. Une erreur ici ne se verrait qu'au build,
// sur les serveurs EAS. eas.json est lu tel quel : pas d'`extends` entre profils.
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
const KEYS = ["APP_VARIANT", "APP_BUNDLE_ID", "APP_NAME", "EAS_PROJECT_ID", "EAS_OWNER", "EXPO_PUBLIC_API_URL"];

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

describe("app.json", () => {
  it("peint l'écran de démarrage et le fond de l'icône adaptative avec le fond du thème", () => {
    const plugins: unknown[] = app.expo.plugins;
    const splash = plugins.find(
      (plugin): plugin is [string, { backgroundColor?: string }] =>
        Array.isArray(plugin) && plugin[0] === "expo-splash-screen",
    );
    const used = [splash?.[1].backgroundColor, app.expo.android.adaptiveIcon.backgroundColor];
    expect(used.map((color) => color?.toLowerCase())).toEqual([colors.background, colors.background]);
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
        ios: { bundleIdentifier: "app.statpulse.mobile.dev" },
        android: { package: "app.statpulse.mobile.dev" },
        extra: { variant: "development" },
      });
      // identifiant de base déclaré dans l'environnement EAS
      const declared = resolve(name, { APP_BUNDLE_ID: "org.example.app" });
      expect(declared.ios?.bundleIdentifier).toBe("org.example.app.dev");
    }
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
});
