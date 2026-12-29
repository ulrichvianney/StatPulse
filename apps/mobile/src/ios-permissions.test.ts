// Textes d'autorisation iOS (Info.plist) : exactement les clés qu'exige le code natif embarqué,
// inventorié dans docs/stores/questionnaires.md (§ 6). Apple refuse un build (ITMS-90683) dont le
// binaire référence une API protégée sans texte d'autorisation : la clé caméra est donc déclarée
// même si l'app ne s'en sert pas, et le texte le dit. Ce test lit la configuration écrite ;
// l'Info.plist produit se vérifie avec `expo config --type introspect` (même section).
import app from "../app.json";
import en from "../locales/en.json";
import fr from "../locales/fr.json";

/** Clé Info.plist → plugin qui l'écrit, et option qui porte le texte anglais de base. */
const REQUIRED = {
  NSPhotoLibraryUsageDescription: ["expo-image-picker", "photosPermission"],
  NSCameraUsageDescription: ["expo-image-picker", "cameraPermission"],
  NSFaceIDUsageDescription: ["expo-secure-store", "faceIDPermission"],
} as const;

type Key = keyof typeof REQUIRED;

const plugins: unknown[] = app.expo.plugins;
const pluginName = (entry: unknown) => (Array.isArray(entry) ? entry[0] : entry);

function pluginOptions(name: string): Record<string, unknown> {
  const plugin = plugins.find(
    (entry): entry is [string, Record<string, unknown>] => Array.isArray(entry) && entry[0] === name,
  );
  if (!plugin) throw new Error(`plugin ${name} sans options dans app.json`);
  return plugin[1];
}

describe("textes d'autorisation iOS", () => {
  it("traduit en français et en anglais exactement les clés exigées", () => {
    const keys = Object.keys(REQUIRED).sort();
    expect(Object.keys(fr.ios).sort()).toEqual(keys);
    expect(Object.keys(en.ios).sort()).toEqual(keys);
  });

  it("donne au texte de base des plugins la version anglaise", () => {
    for (const [key, [plugin, option]] of Object.entries(REQUIRED)) {
      expect({ key, text: pluginOptions(plugin)[option] }).toEqual({ key, text: en.ios[key as Key] });
    }
  });

  it("n'utilise aucun texte par défaut des bibliothèques", () => {
    for (const text of [...Object.values(fr.ios), ...Object.values(en.ios)]) {
      expect(text).toMatch(/^StatPulse /);
      expect(text).not.toMatch(/\$\(PRODUCT_NAME\)|Allow /);
    }
  });

  it("déclare chaque plugin une seule fois et aucune clé d'autorisation à la main", () => {
    // un doublon sans options passerait en premier et remettrait le texte par défaut
    const names = plugins.map(pluginName);
    expect(names).toEqual([...new Set(names)]);
    const infoPlist: Record<string, unknown> = (app.expo.ios as { infoPlist?: Record<string, unknown> }).infoPlist ?? {};
    expect(Object.keys(infoPlist).filter((key) => key.endsWith("UsageDescription"))).toEqual([]);
  });

  it("ne déclare pas le micro, qu'aucun module embarqué n'utilise", () => {
    // `false` retire aussi RECORD_AUDIO, que le plugin ajouterait sinon sur Android
    expect(pluginOptions("expo-image-picker").microphonePermission).toBe(false);
  });
});

describe("autorisations Android du sélecteur de photos", () => {
  it("bloque la caméra déclarée par le manifeste d'expo-image-picker", () => {
    // Avec un texte iOS, `cameraPermission` ne bloque plus CAMERA : app.json la bloque lui-même.
    expect(app.expo.android.blockedPermissions).toEqual(expect.arrayContaining(["android.permission.CAMERA"]));
  });
});
