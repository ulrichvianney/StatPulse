// Avis (Compte → Donner un avis) : version de l'app, choix d'une capture, envoi à l'API.
// La capture n'est envoyée qu'après la case d'accord ; le serveur la réencode sans métadonnées.
// Rien d'autre de l'appareil n'est joint (ni modèle, ni version du système, ni position).
import * as Application from "expo-application";
import { Platform } from "react-native";
import { api, type Schemas } from "@/lib/api";

export const MAX_MESSAGE = 4000;
// même plafond que l'API : 8 Mo de base64, environ 6 Mo d'image
export const MAX_SCREENSHOT_BASE64 = 8 * 1024 * 1024;

export type Screenshot = { uri: string; base64: string };
/** Capture jointe : l'accord fait partie du type, aucun appel ne l'envoie sans lui. */
export type Attachment = { screenshot: Screenshot; consent: true };
export type PickResult = { kind: "picked"; screenshot: Screenshot } | { kind: "canceled" | "tooBig" | "failed" };
export type SendResult =
  | "sent"
  | "tooMany" // 10 avis par 24 h
  | "tooManyScreenshots" // essais avec capture du jour UTC
  | "slowDown" // limite par minute
  | "unreadable"
  | "tooBig"
  | "signedOut"
  | "network"
  | "error";

/** « 1.0.0 (12) » : version et numéro de build, réduits aux caractères acceptés par l'API. */
export function appVersion(): string {
  const version = Application.nativeApplicationVersion ?? "0";
  const build = Application.nativeBuildVersion;
  const text = build ? `${version} (${build})` : version;
  return text.replace(/[^0-9A-Za-z.()+ -]/g, "").slice(0, 32) || "0";
}

export function platform(): "ios" | "android" {
  return Platform.OS === "ios" ? "ios" : "android";
}

/**
 * Galerie du système (aucune permission demandée : sélecteur de photos d'iOS et d'Android).
 * Module chargé à la demande : un client plus ancien, compilé sans lui, garde le reste de l'app
 * et répond « les photos n'ont pas pu s'ouvrir ».
 */
export async function pickScreenshot(): Promise<PickResult> {
  try {
    // require au moment de l'appui (et non import en tête de fichier) : chargement à la demande
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const ImagePicker = require("expo-image-picker") as typeof import("expo-image-picker");
    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ["images"],
      allowsEditing: false,
      allowsMultipleSelection: false,
      quality: 0.7,
      base64: true,
      exif: false,
      // aperçu (uri) en JPEG plutôt qu'en HEIC sur iOS ; le base64 est toujours un JPEG réencodé
      // par le module, sans EXIF
      preferredAssetRepresentationMode: ImagePicker.UIImagePickerPreferredAssetRepresentationMode.Compatible,
    });
    if (result.canceled) return { kind: "canceled" };
    const asset = result.assets[0];
    if (!asset) return { kind: "failed" };
    // image refusée : jamais jointe, donc sa copie part tout de suite
    if (!asset.base64 || asset.base64.length > MAX_SCREENSHOT_BASE64) {
      discardScreenshot({ uri: asset.uri, base64: "" });
      return { kind: asset.base64 ? "tooBig" : "failed" };
    }
    return { kind: "picked", screenshot: { uri: asset.uri, base64: asset.base64 } };
  } catch {
    return { kind: "failed" };
  }
}

/**
 * Supprime la copie que le sélecteur laisse dans le cache de l'app (sur Android, avec l'EXIF
 * d'origine) : après l'envoi, « Retirer », « Remplacer » ou en quittant l'écran.
 */
export function discardScreenshot(screenshot: Screenshot | null): void {
  if (!screenshot) return;
  try {
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const { File } = require("expo-file-system") as typeof import("expo-file-system");
    const file = new File(screenshot.uri);
    if (file.exists) file.delete();
  } catch {
    // copie déjà partie ou module absent : le système vide ce cache de lui-même
  }
}

/** Refus de la capture par le serveur (détail en texte, réencodage) ; null sinon. */
function screenshotRefusal(error: unknown): "tooBig" | "unreadable" | null {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail !== "string" || !detail.startsWith("capture")) return null;
  return detail.startsWith("capture trop grande") ? "tooBig" : "unreadable";
}

/**
 * Trois limites répondent 429 : 10 avis par 24 h (sans Retry-After), les essais avec capture du
 * jour UTC et la limite par minute (avec Retry-After, en secondes).
 */
function limitHit(response: Response, withScreenshot: boolean): SendResult {
  const header = response.headers.get("retry-after");
  if (header === null) return "tooMany";
  if (Number(header) <= 60) return "slowDown";
  return withScreenshot ? "tooManyScreenshots" : "slowDown";
}

export async function sendFeedback(message: string, attachment: Attachment | null): Promise<SendResult> {
  const body: Schemas["FeedbackIn"] = {
    message: message.trim(),
    app_version: appVersion(),
    platform: platform(),
    screenshot: attachment ? { data: attachment.screenshot.base64, consent: attachment.consent } : null,
  };
  try {
    let result = await api.POST("/v1/me/feedback", { body });
    // jeton refusé : le client vient de le renouveler, une écriture se relance une fois
    if (result.response.status === 401) result = await api.POST("/v1/me/feedback", { body });
    const status = result.response.status;
    if (status === 201) return "sent";
    if (status === 429) return limitHit(result.response, attachment !== null);
    if (status === 401) return "signedOut";
    if (status === 422 && attachment) return screenshotRefusal(result.error) ?? "error";
    return "error";
  } catch {
    return "network";
  }
}
