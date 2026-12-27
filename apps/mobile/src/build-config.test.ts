// Profils EAS (eas.json) : variante, environnement EAS et version de pnpm cohérents. Une erreur
// ici ne se verrait qu'au build, sur les serveurs EAS.
import eas from "../eas.json";
import root from "../../../package.json";

type Profile = {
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
    expect(profiles["development-device"].ios?.simulator).toBe(false);
    expect(profiles.development.ios?.simulator).toBe(true);
  });
});
