// Pré-revue des stores (#130) : chaque contrôle sur des entrées synthétiques, sans réseau ni build.
import { deflateRawSync, deflateSync, inflateSync } from "node:zlib";

import { BETTING_WORDS, STORE_WORDS, withoutClubNames } from "../test/forbidden-words.ts";
import { type Apk, bundleHosts, checkApk, unzip } from "./android.ts";
import { checkCaptures, playFormat, pngInfo, toRgb } from "./captures.ts";
import { renderReport, summary, type Finding } from "./findings.ts";
import { BUNDLE_ID, checkIos, type Introspect } from "./ios.ts";
import { checkObligations, checkPaywall, siteHost, type Sources } from "./obligations.ts";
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

describe("URL des fiches Apple", () => {
  it("accepte le domaine provisoire ou un vrai domaine, avec le bon chemin", () => {
    expect(siteHost("https://[DOMAINE]/fr/support", "/fr/support")).toBe("[DOMAINE]");
    expect(siteHost("https://statpulseafro.app/en/legal/privacy", "/en/legal/privacy")).toBe("statpulseafro.app");
    expect(siteHost("https://www.exemple-1.fr/fr/support", "/fr/support")).toBe("www.exemple-1.fr");
  });

  it("refuse HTTP, un autre chemin, un hôte invalide ou une URL absente", () => {
    expect(siteHost("http://statpulseafro.app/fr/support", "/fr/support")).toBeNull();
    expect(siteHost("https://statpulseafro.app/en/support", "/fr/support")).toBeNull();
    expect(siteHost("https://statpulseafro.app/x/fr/support", "/fr/support")).toBeNull();
    expect(siteHost("https://localhost/fr/support", "/fr/support")).toBeNull();
    expect(siteHost("https://user@statpulseafro.app/fr/support", "/fr/support")).toBeNull();
    expect(siteHost(undefined, "/fr/support")).toBeNull();
  });

  const urls = (fr: string, en: string): Sources => ({
    app: { fr: {}, en: {} },
    web: { fr: {}, en: {} },
    appFiles: {},
    webPages: [],
    listings: {
      "apple/fr-FR/support_url": `https://${fr}/fr/support`,
      "apple/fr-FR/privacy_url": `https://${fr}/fr/legal/privacy`,
      "apple/en-US/support_url": `https://${en}/en/support`,
      "apple/en-US/privacy_url": `https://${en}/en/legal/privacy`,
    },
  });
  const messages = (s: Sources) => checkObligations(s).list.map((f) => `${f.level} ${f.message}`);
  const placeholder = (list: string[]) => list.some((m) => m.includes("[DOMAINE] reste à remplacer"));

  it("un seul domaine pour toutes les URL, sans erreur en double", () => {
    const ok = messages(urls("statpulseafro.app", "statpulseafro.app"));
    expect(ok.filter((m) => m.includes("URL") && m.startsWith("error"))).toEqual([]);
    const split = messages(urls("statpulseafro.app", "autre.app"));
    expect(split.filter((m) => m.startsWith("error") && m.includes("URL"))).toEqual([
      "error URL d'assistance et de confidentialité Apple sur un seul domaine : statpulseafro.app, autre.app",
    ]);
    const missing = urls("statpulseafro.app", "statpulseafro.app");
    delete missing.listings["apple/fr-FR/privacy_url"];
    expect(messages(missing).filter((m) => m.startsWith("error") && m.includes("URL"))).toHaveLength(1);
  });

  it("rappelle [DOMAINE] tant qu'il reste dans une fiche ou dans les questionnaires", () => {
    expect(placeholder(messages(urls("[DOMAINE]", "[DOMAINE]")))).toBe(true);
    expect(placeholder(messages(urls("statpulseafro.app", "statpulseafro.app")))).toBe(false);
    expect(placeholder(messages({ ...urls("statpulseafro.app", "statpulseafro.app"), questionnaires: "https://[DOMAINE]/fr" }))).toBe(true);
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

/** Archive zip minimale : une entrée stockée, une compressée (comme un APK). */
function zip(entries: [string, string, boolean][]): Buffer {
  const locals: Buffer[] = [];
  const centrals: Buffer[] = [];
  let offset = 0;
  for (const [name, text, deflate] of entries) {
    const raw = Buffer.from(text, "utf8");
    const data = deflate ? deflateRawSync(raw) : raw;
    const nameBytes = Buffer.from(name, "utf8");
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0);
    local.writeUInt16LE(deflate ? 8 : 0, 8);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(raw.length, 22);
    local.writeUInt16LE(nameBytes.length, 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0);
    central.writeUInt16LE(deflate ? 8 : 0, 10);
    central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(raw.length, 24);
    central.writeUInt16LE(nameBytes.length, 28);
    central.writeUInt32LE(offset, 42);
    locals.push(local, nameBytes, data);
    centrals.push(central, nameBytes);
    offset += 30 + nameBytes.length + data.length;
  }
  const directory = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(directory.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, directory, end]);
}

describe("build Android", () => {
  it("lit les fichiers d'un APK, stockés ou compressés", () => {
    const archive = zip([
      ["assets/app.config", '{"extra":{"variant":"preview"}}', false],
      ["assets/index.android.bundle", "var api='https://api.example.com';", true],
      ["classes.dex", "dex", true],
    ]);
    const files = unzip(archive, (n) => n.startsWith("assets/"));
    expect([...files.keys()]).toEqual(["assets/app.config", "assets/index.android.bundle"]);
    expect(files.get("assets/index.android.bundle")?.toString()).toContain("api.example.com");
  });

  const pkg = "app.statpulseafro.mobile.preview";
  const good: Apk = {
    badging: `package: name='${pkg}' versionCode='1'\nuses-permission: name='android.permission.INTERNET'\nuses-permission: name='com.android.vending.BILLING'\nuses-permission: name='${pkg}.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION'`,
    manifest: "A: http://schemas.android.com/apk/res/android:usesCleartextTraffic(0x01010562)=false",
    bundle: "fetch('https://api.example.com/v1');key='goog_AbCdEfGhIjKlMnOp'",
    appConfig: { extra: { variant: "preview" } },
  };

  it("accepte une build preview conforme", () => {
    const f = checkApk(good, { package: pkg });
    expect(errors(f.list)).toEqual([]);
    expect(f.list.filter((x) => x.level === "warning")).toEqual([]);
  });

  it("refuse débogage, HTTP en clair, AD_ID, permission non justifiée, URL de dev et clé de test", () => {
    const f = checkApk(
      {
        badging: `${good.badging}\napplication-debuggable\nuses-permission: name='com.google.android.gms.permission.AD_ID'\nuses-permission: name='android.permission.BLUETOOTH'`,
        manifest: "A: http://schemas.android.com/apk/res/android:usesCleartextTraffic(0x01010562)=true",
        bundle: "url='http://10.0.2.2:8092/v1';k='test_AbCdEfGhIjKlMnOpQr'",
        appConfig: { extra: { variant: "development" } },
      },
      { package: pkg },
    );
    expect(errors(f.list)).toEqual([
      "variante embarquée : development",
      "build non débogable",
      "HTTP en clair interdit (usesCleartextTraffic)",
      "android.permission.BLUETOOTH : permission non justifiée (ajouter sa raison dans prereview/android.ts ou la bloquer dans app.json)",
      "com.google.android.gms.permission.AD_ID : permission contraire aux déclarations",
      "aucun identifiant publicitaire (AD_ID)",
      "aucune URL de développement dans le bundle : http://10.0.2.2:8092/v1",
      "aucune clé de test ou secrète dans le bundle : 1 trouvée(s)",
    ]);
    expect(f.list.filter((x) => x.level === "warning").map((x) => x.message)).toEqual([
      "aucune clé SDK RevenueCat Android (goog_…) dans le bundle : la build n'aura pas d'achats",
    ]);
  });

  it("repère les URL de développement : réseaux privés, noms réservés, Expo Go", () => {
    const bundle = [
      "a='https://api.statpulse.localhost/v1'",
      "b='http://172.17.0.1:8000'",
      "c='exp://192.168.1.20:8081'",
      "d='http://[::1]:8000'",
      "e='https://api.statpulse.test'",
      "f='https://api.example.com/v1'",
      "g='http://172.32.0.1'",
      "h='fontWeighttp://localhost:8081'",
      "i='anon_0__relativeKeyboardHeighttp://localhost:8081/assets/__node_modules/x.ttf'",
      "k='http://localhost:8081/assets/xhttp://localhost:8000/v1'",
      "l='fontWeighttp://localhost:8000'",
    ].join(";");
    const list = checkApk({ ...good, bundle }, { package: pkg }).list;
    const message = list.find((x) => x.message.startsWith("aucune URL de développement"))?.message;
    expect(list.some((x) => x.message.startsWith("http://localhost:8081/ : valeur de repli de React Native"))).toBe(true);
    expect(message).toBe(
      "aucune URL de développement dans le bundle : https://api.statpulse.localhost/v1, http://172.17.0.1:8000, exp://192.168.1.20:8081, http://[::1]:8000, https://api.statpulse.test, fontWeighttp://localhost:8081, ://localhost:8000/v1, fontWeighttp://localhost:8000",
    );
  });

  it("relève les hôtes sans séparateur, avec requête, identifiants ou schéma chevauché", () => {
    expect(
      bundleHosts(
        "x='https://www.google-analytics.com?x=1';https://sentry.io)https://a.revenuecat.comAccept;dsn='https://k3y@o1.ingest.sentry.io/42';fontWeighttps://api.example.netcolor;http://schemas.example.org/x",
      ),
    ).toEqual(["a.revenuecat.comaccept", "api.example.netcolor", "o1.ingest.sentry.io", "schemas.example.org", "sentry.io", "www.google-analytics.com"]);
  });

  it("relève les hôtes du bundle et refuse un service de suivi non déclaré", () => {
    const bundle = `${good.bundle};a="https://API.RevenueCat.com/v1";b='https://reactnative.dev/docs';c=\`https://www.google-analytics.com/g/collect\`;d="https://o1.ingest.sentry.io:443/api"`;
    expect(bundleHosts(bundle)).toEqual(["api.example.com", "api.revenuecat.com", "o1.ingest.sentry.io", "reactnative.dev", "www.google-analytics.com"]);
    const glued = checkApk({ ...good, bundle: `${good.bundle};"https://o1.ingest.sentry.ioAccept"` }, { package: pkg });
    expect(errors(glued.list)).toHaveLength(1);
    const overlapped = checkApk({ ...good, bundle: `${good.bundle};fontWeighttps://www.google-analytics.com/g` }, { package: pkg });
    expect(errors(overlapped.list)).toHaveLength(1);
    const f = checkApk({ ...good, bundle }, { package: pkg });
    expect(errors(f.list)).toEqual([
      "service de statistiques, de publicité ou de rapports de plantage dans le bundle, déclaré absent dans questionnaires.md : o1.ingest.sentry.io, www.google-analytics.com",
    ]);
    const clean = checkApk(good, { package: pkg }).list.map((x) => x.message);
    expect(clean).toContain("aucun service de statistiques, de publicité ni de rapports de plantage parmi les 1 hôte(s) cité(s) par le bundle");
    expect(clean).toContain("hôtes des URL citées par le bundle : api.example.com");
  });
});

/** PNG RVBA 8 bits, chaque ligne filtrée avec le filtre filters[y % 5] (0 à 4). */
function rgbaPng(width: number, height: number, pixel: (x: number, y: number) => number[], filters = [0, 1, 2, 3, 4]): Buffer {
  const stride = width * 4;
  const rows: Buffer[] = [];
  let previous = Buffer.alloc(stride);
  for (let y = 0; y < height; y++) {
    const line = Buffer.from(Array.from({ length: width }, (_, x) => pixel(x, y)).flat());
    const filter = filters[y % filters.length];
    const out = Buffer.alloc(stride + 1);
    out[0] = filter;
    for (let i = 0; i < stride; i++) {
      const a = i >= 4 ? line[i - 4] : 0;
      const b = previous[i];
      const c = i >= 4 ? previous[i - 4] : 0;
      const p = a + b - c;
      const [pa, pb, pc] = [Math.abs(p - a), Math.abs(p - b), Math.abs(p - c)];
      const pr = pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      const pred = [0, a, b, (a + b) >> 1, pr][filter];
      out[i + 1] = (line[i] - pred) & 0xff;
    }
    rows.push(out);
    previous = line;
  }
  const chunk = (type: string, body: Buffer) => {
    const head = Buffer.alloc(8);
    head.writeUInt32BE(body.length, 0);
    head.write(type, 4, "latin1");
    return Buffer.concat([head, body, Buffer.alloc(4)]); // CRC non lu par toRgb
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8;
  ihdr[9] = 6;
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", ihdr),
    chunk("IDAT", deflateSync(Buffer.concat(rows))),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

/** Pixels RVB d'un PNG produit par toRgb (filtre 0 sur chaque ligne). */
function rgbPixels(png: Buffer): number[][] {
  const { width } = pngInfo(png)!;
  const length = png.readUInt32BE(33);
  const raw = inflateSync(png.subarray(41, 41 + length));
  const stride = 1 + width * 3;
  const out: number[][] = [];
  for (let at = 0; at < raw.length; at += stride) {
    expect(raw[at]).toBe(0);
    for (let x = 0; x < width; x++) out.push([...raw.subarray(at + 1 + x * 3, at + 4 + x * 3)]);
  }
  return out;
}

describe("captures", () => {
  const color = (x: number, y: number) => [(x * 37 + y * 11) & 0xff, (x * 5 + y * 91) & 0xff, (x * y + 7) & 0xff, 255];

  test("RVBA vers RVB : les cinq filtres de ligne sont défaits, l'alpha retiré", () => {
    const png = rgbaPng(9, 10, color);
    const rgb = toRgb(png);
    expect(pngInfo(rgb)).toMatchObject({ width: 9, height: 10, bitDepth: 8, colorType: 2 });
    const expected = Array.from({ length: 10 }, (_, y) => Array.from({ length: 9 }, (_, x) => color(x, y).slice(0, 3))).flat();
    expect(rgbPixels(rgb)).toEqual(expected);
  });

  test("formats de Google Play : 1080 × 2400 refusé, 1080 × 1920 accepté et en 9:16", () => {
    expect(playFormat(1080, 2400)).toEqual({ accepted: false, featured: false });
    expect(playFormat(1080, 1920)).toEqual({ accepted: true, featured: true });
    expect(playFormat(1080, 2160)).toEqual({ accepted: true, featured: false });
    expect(playFormat(300, 500).accepted).toBe(false);
  });

  const header = (width: number, height: number) => {
    const png = rgbaPng(1, 1, () => [0, 0, 0, 255]);
    png.writeUInt32BE(width, 16);
    png.writeUInt32BE(height, 20);
    return png;
  };

  test("série complète au bon format : aucune erreur", () => {
    const shots = new Map(["1-matchs", "2-probabilites", "3-pourquoi", "5-track-record", "6-vip", "7-compte"].map((s) => [s, header(1080, 1920)]));
    const f = checkCaptures("fr", shots);
    expect(f.list.filter((x) => x.level !== "ok")).toEqual([]);
  });

  test("format de l'émulateur par défaut refusé, VIP absent signalé, écran manquant en erreur", () => {
    const shots = new Map(["1-matchs", "2-probabilites", "5-track-record"].map((s) => [s, header(1080, 2400)]));
    shots.set("7-compte", Buffer.from("pas une image"));
    const f = checkCaptures("en", shots);
    const errors = f.list.filter((x) => x.level === "error").map((x) => x.message);
    expect(errors).toEqual(expect.arrayContaining([expect.stringContaining("3-pourquoi"), expect.stringContaining("1080 × 2400 refusé"), "7-compte : ce n'est pas un PNG"]));
    expect(f.list.some((x) => x.level === "warning" && x.message.includes("VIP"))).toBe(true);
  });
});
