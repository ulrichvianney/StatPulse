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
export type PickResult = { kind: "picked"; screenshot: Screenshot } | { kind: "canceled" | "tooBig" | "failed" };
export type SendResult = "sent" | "tooMany" | "unreadable" | "signedOut" | "network" | "error";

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
      // JPEG plutôt que HEIC sur iOS : format lu par le serveur
      preferredAssetRepresentationMode: ImagePicker.UIImagePickerPreferredAssetRepresentationMode.Compatible,
    });
    if (result.canceled) return { kind: "canceled" };
    const asset = result.assets[0];
    if (!asset?.base64) return { kind: "failed" };
    if (asset.base64.length > MAX_SCREENSHOT_BASE64) return { kind: "tooBig" };
    return { kind: "picked", screenshot: { uri: asset.uri, base64: asset.base64 } };
  } catch {
    return { kind: "failed" };
  }
}

function aboutScreenshot(error: unknown): boolean {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  return typeof detail === "string" && detail.includes("capture");
}

export async function sendFeedback(message: string, screenshot: Screenshot | null): Promise<SendResult> {
  const body: Schemas["FeedbackIn"] = {
    message: message.trim(),
    app_version: appVersion(),
    platform: platform(),
    screenshot: screenshot ? { data: screenshot.base64, consent: true } : null,
  };
  try {
    let result = await api.POST("/v1/me/feedback", { body });
    // jeton refusé : le client vient de le renouveler, une écriture se relance une fois
    if (result.response.status === 401) result = await api.POST("/v1/me/feedback", { body });
    const status = result.response.status;
    if (status === 201) return "sent";
    if (status === 429) return "tooMany";
    if (status === 401) return "signedOut";
    if (status === 422 && screenshot && aboutScreenshot(result.error)) return "unreadable";
    return "error";
  } catch {
    return "network";
  }
}
