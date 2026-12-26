// Notifications : permission demandée au bon moment (quand l'utilisateur active une alerte ou
// suit un match, jamais au lancement), jeton Expo Push enregistré côté serveur, ouverture du
// match quand on touche une notification. Le serveur applique le plafond et la pause.
import Constants from "expo-constants";
import * as Device from "expo-device";
import * as Notifications from "expo-notifications";
import { router, useRootNavigationState } from "expo-router";
import { useEffect } from "react";
import { Platform } from "react-native";
import { api } from "./api";
import { deviceTimeZone } from "./format";
import type { Locale } from "./messages";

let lastToken: string | null = null;

/** Identifiant du projet EAS, nécessaire au jeton Expo Push (absent tant qu'EAS n'est pas lié). */
export function easProjectId(): string | undefined {
  const extra = Constants.expoConfig?.extra as { eas?: { projectId?: string } } | undefined;
  return extra?.eas?.projectId ?? Constants.easConfig?.projectId ?? undefined;
}

export type PushResult = "registered" | "denied" | "unavailable" | "unconfigured" | "error";

/**
 * Demande la permission puis enregistre l'appareil. À appeler sur une action de l'utilisateur.
 * `unconfigured` : projet EAS absent (développement local) ; `unavailable` : simulateur iOS.
 */
export async function enablePush(locale: Locale): Promise<PushResult> {
  if (Platform.OS === "web") return "unavailable";
  if (Platform.OS === "ios" && !Device.isDevice) return "unavailable";
  const projectId = easProjectId();
  if (!projectId) return "unconfigured";
  try {
    if (Platform.OS === "android") {
      await Notifications.setNotificationChannelAsync("default", {
        name: "StatPulse",
        // eslint-disable-next-line import/namespace -- énumération réexportée par `export *`
        importance: Notifications.AndroidImportance.DEFAULT,
      });
    }
    let { status } = await Notifications.getPermissionsAsync();
    if (status !== "granted") status = (await Notifications.requestPermissionsAsync()).status;
    if (status !== "granted") return "denied";
    const { data: token } = await Notifications.getExpoPushTokenAsync({ projectId });
    const { response } = await api.POST("/v1/me/devices", {
      body: {
        expo_token: token,
        platform: Platform.OS === "ios" ? "ios" : "android",
        locale,
        timezone: deviceTimeZone(),
      },
    });
    if (!response.ok) return "error";
    lastToken = token;
    return "registered";
  } catch {
    return "error";
  }
}

/** Retire l'appareil du compte (déconnexion, suppression) : plus aucune notification ici. */
export async function unregisterDevice() {
  if (!lastToken) {
    const projectId = easProjectId();
    if (!projectId) return;
    try {
      const { status } = await Notifications.getPermissionsAsync();
      if (status !== "granted") return;
      lastToken = (await Notifications.getExpoPushTokenAsync({ projectId })).data;
    } catch {
      return;
    }
  }
  await api.DELETE("/v1/me/devices", { body: { expo_token: lastToken } }).catch(() => undefined);
  lastToken = null;
}

/** Données d'une notification -> identifiant du match à ouvrir (ou rien). */
export function fixtureFromData(data: unknown): number | null {
  const id = (data as { fixture_id?: unknown } | null)?.fixture_id;
  return typeof id === "number" && Number.isInteger(id) && id > 0 ? id : null;
}

/** Toucher une notification (app ouverte ou lancée par elle) ouvre la fiche du match. */
// notification déjà traitée (la dernière réponse reste disponible après coup)
let handled: string | null = null;

export function useNotificationRouting() {
  const response = Notifications.useLastNotificationResponse();
  // app lancée par la notification : attendre que la navigation soit montée
  const ready = Boolean(useRootNavigationState()?.key);
  useEffect(() => {
    if (!response || !ready) return;
    const key = response.notification.request.identifier;
    if (key === handled) return;
    handled = key;
    const id = fixtureFromData(response.notification.request.content.data);
    if (id !== null) router.push({ pathname: "/match/[id]", params: { id: String(id) } });
  }, [response, ready]);
}

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});
