// Textes d'autorisation iOS (Info.plist) : exactement les clés qu'exige le code natif embarqué,
// inventorié dans docs/stores/questionnaires.md (section 6). Apple refuse une build (ITMS-90683)
// dont le binaire référence une API protégée sans texte d'autorisation : la clé caméra est donc
// déclarée même si l'app ne s'en sert pas, et le texte le dit.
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

function pluginOptions(name: string): Record<string, unknown> {
  const plugins: unknown[] = app.expo.plugins;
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

  it("ne déclare pas le micro, qu'aucun module embarqué n'utilise", () => {
    expect(pluginOptions("expo-image-picker").microphonePermission).toBe(false);
  });
});

describe("autorisations Android du sélecteur de photos", () => {
  it("bloque la caméra et le micro déclarés par expo-image-picker", () => {
    // Avec un texte iOS, `cameraPermission` ne bloque plus CAMERA : app.json la bloque lui-même.
    expect(app.expo.android.blockedPermissions).toEqual(expect.arrayContaining(["android.permission.CAMERA"]));
    expect(pluginOptions("expo-image-picker").microphonePermission).toBe(false); // bloque RECORD_AUDIO
  });
});
