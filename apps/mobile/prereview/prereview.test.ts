// Pré-revue des stores (#130) : chaque contrôle sur des entrées synthétiques, sans réseau ni build.
import { BETTING_WORDS, STORE_WORDS, withoutClubNames } from "../test/forbidden-words.ts";
import { renderReport, summary, type Finding } from "./findings.ts";
import { BUNDLE_ID, checkIos, type Introspect } from "./ios.ts";
import { checkPaywall, type Sources } from "./obligations.ts";
import { checkQuestionnaires, LOCAL_ONLY } from "./questionnaires.ts";
import { checkSite, SITE_PATHS } from "./site.ts";
import { checkTexts, strings } from "./texts.ts";

const levels = (list: readonly Finding[]) => list.map((f) => f.level);
const errors = (list: readonly Finding[]) => list.filter((f) => f.level === "error").map((f) => f.message);

describe("textes", () => {
  it("signale le mot et son chemin, après avoir retiré ce qui est permis", () => {
    const f = checkTexts([
      { name: "app (fr)", texts: strings({ a: { b: "Analyse mise à jour" }, c: ["Misez gros"] }), words: BETTING_WORDS },
      {
        name: "fiches",
        texts: [["apple/fr-FR/description", "Le Paris Saint-Germain reçoit Lyon."]],
        words: [...BETTING_WORDS, ...STORE_WORDS],
        clean: withoutClubNames,
      },
    ]);
    expect(errors(f.list)).toEqual(["app (fr) : c[0] : « Misez »"]);
    expect(levels(f.list)).toEqual(["error", "ok"]);
  });
});

const goodIos: Introspect = {
  ios: {
    bundleIdentifier: BUNDLE_ID,
    infoPlist: {
      ITSAppUsesNonExemptEncryption: false,
      NSAppTransportSecurity: { NSAllowsArbitraryLoads: false },
      NSPhotoLibraryUsageDescription: "photos",
      NSFaceIDUsageDescription: "pas de Face ID",
    },
    entitlements: { "com.apple.developer.applesignin": ["Default"], "aps-environment": "production" },
  },
};
const deps = ["expo-image-picker", "expo-secure-store", "expo-dev-client"];
const locales = {
  fr: { NSPhotoLibraryUsageDescription: "photos", NSFaceIDUsageDescription: "Face ID" },
  en: { NSPhotoLibraryUsageDescription: "photos", NSFaceIDUsageDescription: "Face ID" },
};

describe("iOS", () => {
  it("accepte une configuration conforme", () => {
    expect(errors(checkIos(goodIos, deps, locales).list)).toEqual([]);
  });

  it("refuse HTTP en clair, APNs de développement, suivi, texte orphelin ou non traduit", () => {
    const plist = {
      ...goodIos.ios?.infoPlist,
      NSAppTransportSecurity: { NSAllowsArbitraryLoads: true },
      NSUserTrackingUsageDescription: "suivi",
      NSBluetoothAlwaysUsageDescription: "bluetooth",
      NSCameraUsageDescription: "caméra",
    };
    const config = { ios: { ...goodIos.ios, infoPlist: plist, entitlements: { "aps-environment": "development" } } };
    const found = errors(checkIos(config, deps, { ...locales, en: { NSPhotoLibraryUsageDescription: "photos" } }).list);
    expect(found).toEqual([
      "HTTPS seulement (App Transport Security sans exception)",
      "Sign in with Apple déclaré (guideline 4.8 : l'app propose aussi Google)",
      "notifications : APNs development",
      "NSFaceIDUsageDescription (expo-secure-store) traduit en français et en anglais : manque en",
      "NSUserTrackingUsageDescription présent : contraire aux déclarations (aucun suivi, aucune localisation)",
      "NSBluetoothAlwaysUsageDescription : texte d'autorisation sans bibliothèque connue qui l'exige",
      "NSCameraUsageDescription (expo-image-picker) traduit en français et en anglais : manque fr, en",
    ]);
  });

  it("texte d'une bibliothèque absente, traduction en trop, texte du client de développement", () => {
    const plist = { ...goodIos.ios?.infoPlist, NSLocalNetworkUsageDescription: "Expo Dev Launcher…" };
    const f = checkIos({ ios: { ...goodIos.ios, infoPlist: plist } }, ["expo-image-picker", "expo-dev-client"], {
      fr: { ...locales.fr, NSMicrophoneUsageDescription: "micro" },
      en: locales.en,
    });
    expect(errors(f.list)).toEqual([
      "NSFaceIDUsageDescription : expo-secure-store n'est pas une dépendance de l'app, texte en trop",
      "locales/fr.json traduit NSMicrophoneUsageDescription, absent de la configuration : texte en trop",
    ]);
    expect(f.list.filter((x) => x.level === "warning")).toHaveLength(1);
  });
});

describe("questionnaires", () => {
  const md = "| Adresse | `users.email` |\n| Jeton | `devices` |\nRevenueCat (`react-native-purchases`)";

  it("chaque table et chaque SDK qui collecte doivent être cités ; toute dépendance doit être classée", () => {
    const f = checkQuestionnaires(md, { users: ["id", "email"], devices: ["token"], refresh_tokens: ["token_hash"] }, [
      "react-native-purchases",
      "expo-image-picker",
      "zustand",
      "some-analytics-sdk",
    ]);
    expect(errors(f.list)).toEqual([
      "table `refresh_tokens` (1 colonnes) dans l'inventaire des données",
      "expo-image-picker (capture d'écran jointe à un avis) cité dans les questionnaires",
      "some-analytics-sdk : dépendance non classée ; dire si elle collecte des données (prereview/questionnaires.ts), puis mettre à jour les questionnaires",
    ]);
  });

  it("classe toutes les dépendances actuelles de l'app", () => {
    const pkg = require("../package.json") as { dependencies: Record<string, string> };
    const f = checkQuestionnaires("", {}, Object.keys(pkg.dependencies));
    expect(errors(f.list).filter((m) => m.includes("non classée"))).toEqual([]);
    expect(LOCAL_ONLY).toContain("zustand");
  });
});

describe("paywall", () => {
  const vip = (legal: string) => ({ legal, restore: "Restaurer", plans: { WEEKLY: { name: "H" }, MONTHLY: { name: "M" }, ANNUAL: { name: "A" } } });
  const sources = (screen: string, legal = "Renouvelé automatiquement, résiliation 24 h avant."): Sources => ({
    app: { fr: { vip: vip(legal) }, en: { vip: vip("Renews automatically unless cancelled 24 h before.") } },
    web: { fr: {}, en: {} },
    appFiles: { "src/app/vip.tsx": screen },
    webPages: [],
    listings: {},
  });
  const screen = '{p.price} testID="vip-restore" await restore() page: "terms" page: "privacy"';

  it("exige prix du store, restauration, liens légaux et renouvellement annoncé", () => {
    expect(errors(checkPaywall(sources(screen)).list)).toEqual([]);
    expect(errors(checkPaywall(sources('testID="vip-restore" restore() "4,99 €"', "Abonnement mensuel.")).list)).toEqual([
      "renouvellement automatique et résiliation 24 h avant, annoncés (fr)",
      "prix affiché tel que le donne le store (aucun prix écrit en dur)",
      "liens des conditions d'utilisation et de la confidentialité sur le paywall (Apple 3.1.2)",
    ]);
  });

  it("signale le numéro d'aide français, à adapter aux pays de lancement", () => {
    const f = checkPaywall(sources(screen, "Renouvelé, 24 h avant. Appelez le 09 74 75 13 13."));
    expect(f.list.filter((x) => x.level === "warning")).toHaveLength(1);
  });
});

describe("site en ligne", () => {
  it("sans adresse : non vérifié ; avec : chaque page doit répondre 200 avec un titre", async () => {
    expect(levels((await checkSite(undefined, jest.fn())).list)).toEqual(["warning"]);
    const fetchUrl = jest.fn(async (url: string) => ({
      status: url.endsWith("/en/support") ? 404 : 200,
      text: async () => "<html><h1>Titre</h1></html>",
    }));
    const f = await checkSite("https://statpulse.example/", fetchUrl);
    expect(fetchUrl).toHaveBeenCalledWith("https://statpulse.example/fr/support");
    expect(errors(f.list)).toEqual(["/en/support : HTTP 404"]);
    expect(f.list).toHaveLength(SITE_PATHS.length);
  });
});

describe("rapport", () => {
  it("met les erreurs et les points à vérifier en tête, puis le détail par rubrique", () => {
    const list: Finding[] = [
      { level: "ok", area: "A", message: "un" },
      { level: "error", area: "B", message: "deux" },
      { level: "warning", area: "A", message: "trois" },
    ];
    expect(summary(list)).toEqual({ errors: 1, warnings: 1, ok: 1 });
    const md = renderReport(list, { date: "2026-12-30 12:00 UTC", inputs: ["entrée"] });
    expect(md.indexOf("## Erreurs bloquantes")).toBeLessThan(md.indexOf("## À vérifier"));
    expect(md).toContain("- **B** : deux");
    expect(md).toContain("### A\n\n- ok : un\n- à vérifier : trois");
  });
});
