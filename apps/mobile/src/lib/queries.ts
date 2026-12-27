// Lectures de l'API via TanStack Query. La clé contient le lecteur (`viewer`) : une réponse
// filtrée pour un compte gratuit n'est jamais resservie à un compte VIP, et inversement.
import { getLocales } from "expo-localization";
import { Platform } from "react-native";
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./api";
import { useViewer } from "@/stores/viewer";
import { useSessionStore } from "./session";
import { monthBounds } from "./days";
import { deviceTimeZone } from "./format";

export function useFixtures(date: string, enabled = true) {
  const viewer = useViewer();
  const tz = deviceTimeZone();
  return useQuery({
    queryKey: ["fixtures", date, tz, viewer],
    enabled,
    queryFn: async () =>
      unwrap(await api.GET("/v1/fixtures", { params: { query: { date, tz, limit: 200 } } })),
  });
}

/** Jours du mois (AAAA-MM) qui comptent des matchs, dans le fuseau de l'appareil (calendrier). */
export function useFixtureDays(month: string, enabled = true) {
  const tz = deviceTimeZone();
  const { from, to } = monthBounds(month);
  return useQuery({
    queryKey: ["fixture-days", month, tz],
    enabled,
    queryFn: async () => unwrap(await api.GET("/v1/fixtures/days", { params: { query: { from, to, tz } } })),
    staleTime: 5 * 60_000,
  });
}

export function useFixture(id: number) {
  const viewer = useViewer();
  return useQuery({
    queryKey: ["fixture", id, viewer],
    queryFn: async () =>
      unwrap(await api.GET("/v1/fixtures/{fixture_id}", { params: { path: { fixture_id: id } } })),
  });
}

export function usePrediction(id: number, enabled = true) {
  const viewer = useViewer();
  return useQuery({
    queryKey: ["prediction", id, viewer],
    enabled,
    queryFn: async () =>
      unwrap(
        await api.GET("/v1/fixtures/{fixture_id}/prediction", {
          params: { path: { fixture_id: id } },
        }),
      ),
  });
}

export function useTrackRecord() {
  return useQuery({
    queryKey: ["track-record"],
    queryFn: async () => unwrap(await api.GET("/v1/track-record")),
  });
}

/** Drapeaux d'affichage décidés par le serveur (compositions officielles, etc.). */
export function useAppConfig() {
  const platform = Platform.OS === "ios" || Platform.OS === "android" ? Platform.OS : "web";
  // drapeaux par pays : région de l'appareil (2 lettres), sinon tous pays
  const region = getLocales()[0]?.regionCode?.toUpperCase();
  const country = region && /^[A-Z]{2}$/.test(region) ? region : undefined;
  return useQuery({
    queryKey: ["app-config", platform, country ?? "*"],
    queryFn: async () => unwrap(await api.GET("/v1/config", { params: { query: { platform, country } } })),
    staleTime: 10 * 60_000,
  });
}

export function useBacktest() {
  return useQuery({
    queryKey: ["backtest"],
    queryFn: async () => unwrap(await api.GET("/v1/track-record/backtest")),
  });
}

export function useLedgerDay(day: string) {
  return useQuery({
    queryKey: ["ledger-day", day],
    queryFn: async () =>
      unwrap(await api.GET("/v1/ledger/days/{day}", { params: { path: { day } } })),
  });
}

export function useLedgerDays(limit = 14) {
  return useQuery({
    queryKey: ["ledger-days", limit],
    queryFn: async () => unwrap(await api.GET("/v1/ledger/days", { params: { query: { limit } } })),
  });
}

// --------------------------------------------------------------------------- compte
// Jamais persisté hors ligne (racines absentes de PERSISTED_ROOTS).

const useSigned = () => useSessionStore((s) => s.status === "signed");

export function useNotificationPreferences() {
  const signed = useSigned();
  return useQuery({
    queryKey: ["me", "notifications"],
    enabled: signed,
    queryFn: async () => unwrap(await api.GET("/v1/me/notifications")),
  });
}

export function useResponsibleGaming() {
  const signed = useSigned();
  return useQuery({
    queryKey: ["me", "responsible-gaming"],
    enabled: signed,
    queryFn: async () => unwrap(await api.GET("/v1/me/responsible-gaming")),
  });
}

export function useFollows() {
  const signed = useSigned();
  return useQuery({
    queryKey: ["me", "follows"],
    enabled: signed,
    queryFn: async () => unwrap(await api.GET("/v1/me/follows")),
  });
}
