// Lectures de l'API via TanStack Query. La clé contient le lecteur (`viewer`) : une réponse
// filtrée pour un compte gratuit n'est jamais resservie à un compte VIP, et inversement.
import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "./api";
import { deviceTimeZone } from "./format";

/** Identifiant du lecteur courant (anonyme tant que le module de session ne l'a pas fixé). */
let viewer = "anon";
export const setViewerKey = (key: string) => {
  viewer = key;
};
export const viewerKey = () => viewer;

export function useFixtures(date: string) {
  const tz = deviceTimeZone();
  return useQuery({
    queryKey: ["fixtures", date, tz, viewer],
    queryFn: async () =>
      unwrap(await api.GET("/v1/fixtures", { params: { query: { date, tz, limit: 200 } } })),
  });
}

export function useFixture(id: number) {
  return useQuery({
    queryKey: ["fixture", id, viewer],
    queryFn: async () =>
      unwrap(await api.GET("/v1/fixtures/{fixture_id}", { params: { path: { fixture_id: id } } })),
  });
}

export function usePrediction(id: number, enabled = true) {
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
