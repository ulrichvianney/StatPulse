// Build Android de test (APK preview) : permissions du manifeste fusionné, réglages de sécurité,
// et ce que le bundle JavaScript embarque (aucune URL de développement ni clé de test).
import { inflateRawSync } from "node:zlib";

import { Findings } from "./findings.ts";

/** Permissions admises, chacune avec la fonction de l'app qui l'utilise. */
export const PERMISSIONS: Record<string, string> = {
  "android.permission.INTERNET": "appels à l'API",
  "android.permission.ACCESS_NETWORK_STATE": "détection du mode hors ligne (netinfo)",
  "android.permission.ACCESS_WIFI_STATE": "type de connexion (netinfo), sans demande à l'utilisateur",
  "android.permission.POST_NOTIFICATIONS": "notifications (Android 13 et suivants)",
  "android.permission.VIBRATE": "notifications",
  "android.permission.RECEIVE_BOOT_COMPLETED": "notifications (expo-notifications)",
  "android.permission.WAKE_LOCK": "réception des notifications (FCM)",
  "com.google.android.c2dm.permission.RECEIVE": "réception des notifications (FCM)",
  "com.android.vending.BILLING": "abonnement par Google Play (RevenueCat)",
  "android.permission.USE_BIOMETRIC": "expo-secure-store (jamais demandée : aucune authentification biométrique)",
  "android.permission.USE_FINGERPRINT": "expo-secure-store (jamais demandée : aucune authentification biométrique)",
};
/** Permissions contraires aux déclarations : identifiant publicitaire, caméra, micro, stockage, position. */
const REFUSED =
  /^(com\.google\.android\.gms\.permission\.AD_ID|android\.permission\.(CAMERA|RECORD_AUDIO|READ_EXTERNAL_STORAGE|WRITE_EXTERNAL_STORAGE|READ_MEDIA_\w+|ACCESS_\w*LOCATION|READ_CONTACTS|SYSTEM_ALERT_WINDOW|READ_PHONE_STATE))$/;

/** Fichiers d'une archive zip (APK), lus sans dépendance : répertoire central, puis données. */
export function unzip(archive: Buffer, wanted: (name: string) => boolean): Map<string, Buffer> {
  let eocd = archive.length - 22;
  while (eocd >= 0 && archive.readUInt32LE(eocd) !== 0x06054b50) eocd -= 1;
  if (eocd < 0) throw new Error("archive zip illisible (fin du répertoire central introuvable)");
  const entries = archive.readUInt16LE(eocd + 10);
  let at = archive.readUInt32LE(eocd + 16);
  const out = new Map<string, Buffer>();
  for (let i = 0; i < entries; i += 1) {
    if (archive.readUInt32LE(at) !== 0x02014b50) throw new Error("répertoire central zip invalide");
    const method = archive.readUInt16LE(at + 10);
    const size = archive.readUInt32LE(at + 20);
    const nameLength = archive.readUInt16LE(at + 28);
    const extra = archive.readUInt16LE(at + 30);
    const comment = archive.readUInt16LE(at + 32);
    const local = archive.readUInt32LE(at + 42);
    const name = archive.toString("utf8", at + 46, at + 46 + nameLength);
    at += 46 + nameLength + extra + comment;
    if (!wanted(name)) continue;
    const start = local + 30 + archive.readUInt16LE(local + 26) + archive.readUInt16LE(local + 28);
    const data = archive.subarray(start, start + size);
    if (method === 0) out.set(name, Buffer.from(data));
    else if (method === 8) out.set(name, inflateRawSync(data));
    else throw new Error(`${name} : compression zip ${method} non prise en charge`);
  }
  return out;
}

export type Apk = {
  /** sortie de `aapt2 dump badging` */
  badging: string;
  /** sortie de `aapt2 dump xmltree --file AndroidManifest.xml` */
  manifest: string;
  /** bundle JavaScript (Hermes ou texte), lu en latin1 */
  bundle: string;
  /** assets/app.config : configuration Expo embarquée */
  appConfig: { extra?: { variant?: string } } | null;
};

/** Statistiques, publicité, attribution, rapports de plantage : déclarés absents (questionnaires.md).
 * Sans ancre de fin : deux chaînes Hermes collées allongent le nom (« sentry.ioAccept »). */
const TRACKING_HOSTS =
  /(?:^|\.)(?:google-analytics\.com|app-measurement\.com|firebase-settings\.crashlytics\.com|crashlytics\.com|doubleclick\.net|googlesyndication\.com|googleadservices\.com|admob\.com|sentry\.io|bugsnag\.com|amplitude\.com|segment\.(?:io|com)|mixpanel\.com|appsflyer\.com|adjust\.com|branch\.io|graph\.facebook\.com|connect\.facebook\.net|onesignal\.com|braze\.com|clevertap\.com|datadoghq\.com|newrelic\.com|hotjar\.com)/;
// hôte après « :// » (et un éventuel « clé@ », comme dans un DSN), quel que soit le schéma : Hermes
// fait chevaucher ses chaînes (« fontWeight » + « https://… » donne « fontWeighttps://… »), le
// schéma n'est donc pas toujours entier ; pas d'anticipation sur le séparateur non plus
const URL_HOST = /:\/\/(?:[^\s/@"'`]{1,200}@)?([a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*\.[a-z]{2,24})/gi;

/** Hôtes des URL citées par le bundle JavaScript (l'API, RevenueCat, Expo, liens de documentation…). */
export function bundleHosts(bundle: string): string[] {
  return [...new Set([...bundle.matchAll(URL_HOST)].map((m) => m[1].toLowerCase()))].sort();
}

// boucle locale, réseaux privés, émulateur, noms réservés aux essais (RFC 6761), Expo Go ; schéma
// facultatif, pour la même raison que URL_HOST ; la fin s'arrête au « :// » suivant, pour qu'une URL
// collée derrière soit relevée à part (et jamais couverte par l'exemption ci-dessous)
const DEV_URL =
  /(?:[a-z][a-z0-9+.-]*)?:\/\/(?:localhost|[\w.-]+\.(?:localhost|invalid|test|local|example)|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1?\]|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+)(?![\w.-])(?::\d+)?(?:(?!:\/\/)[^\s"'\\])*/gi;
// valeur de repli de React Native (Libraries/Core/Devtools/getDevServer.js), présente dans tout
// bundle et lue seulement en développement ; Metro écoute sur 8081, l'API de dev sur 8000
const RN_DEV_SERVER_FALLBACK = /^(?:[a-z][a-z0-9+.-]*)?:\/\/localhost:8081\//i;
const TEST_KEYS = /\b(?:test_[A-Za-z0-9]{16,}|sk_[A-Za-z0-9]{16,}|strp_[A-Za-z0-9]{16,})\b/g;

export function checkApk(apk: Apk, expected: { package: string }): Findings {
  const f = new Findings("Build Android de test");
  const pkg = /package: name='([^']+)'/.exec(apk.badging)?.[1];
  f.check(pkg === expected.package, `paquet ${pkg ?? "inconnu"} (attendu ${expected.package})`);
  const variant = apk.appConfig?.extra?.variant;
  f.check(variant === "preview" || variant === "production", `variante embarquée : ${variant ?? "inconnue"}`);
  f.check(!/application-debuggable/.test(apk.badging), "build non débogable");
  f.check(!/usesCleartextTraffic\([^)]*\)=(?:true|\(type 0x12\)0xffffffff)/.test(apk.manifest), "HTTP en clair interdit (usesCleartextTraffic)");

  const permissions = [...apk.badging.matchAll(/uses-permission(?:-sdk-23)?: name='([^']+)'/g)].map((m) => m[1]);
  for (const name of [...new Set(permissions)].sort()) {
    if (REFUSED.test(name)) f.error(`${name} : permission contraire aux déclarations`);
    else if (PERMISSIONS[name]) f.ok(`${name} : ${PERMISSIONS[name]}`);
    else if (name === `${expected.package}.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION`) f.ok(`${name} : technique (AndroidX), sans demande`);
    else f.error(`${name} : permission non justifiée (ajouter sa raison dans prereview/android.ts ou la bloquer dans app.json)`);
  }
  f.check(!permissions.includes("com.google.android.gms.permission.AD_ID"), "aucun identifiant publicitaire (AD_ID)");

  const found = [...new Set(apk.bundle.match(DEV_URL) ?? [])];
  const devUrls = found.filter((url) => !RN_DEV_SERVER_FALLBACK.test(url));
  if (found.length > devUrls.length) {
    f.ok("http://localhost:8081/ : valeur de repli de React Native (getDevServer), lue seulement en développement");
  }
  f.check(devUrls.length === 0, `aucune URL de développement dans le bundle${devUrls.length ? ` : ${devUrls.join(", ")}` : ""}`);
  const keys = [...new Set(apk.bundle.match(TEST_KEYS) ?? [])];
  f.check(keys.length === 0, `aucune clé de test ou secrète dans le bundle${keys.length ? ` : ${keys.length} trouvée(s)` : ""}`);
  const hosts = bundleHosts(apk.bundle);
  const tracking = hosts.filter((h) => TRACKING_HOSTS.test(h));
  f.check(
    tracking.length === 0,
    tracking.length
      ? `service de statistiques, de publicité ou de rapports de plantage dans le bundle, déclaré absent dans questionnaires.md : ${tracking.join(", ")}`
      : `aucun service de statistiques, de publicité ni de rapports de plantage parmi les ${hosts.length} hôte(s) cité(s) par le bundle`,
  );
  if (hosts.length) f.ok(`hôtes des URL citées par le bundle : ${hosts.join(", ")}`);
  if (!/\bgoog_[A-Za-z0-9]{10,}/.test(apk.bundle)) {
    f.warn("aucune clé SDK RevenueCat Android (goog_…) dans le bundle : la build n'aura pas d'achats");
  }
  return f;
}
