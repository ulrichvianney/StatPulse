// TanStack Query : cache, reprise après coupure (NetInfo), relecture au retour au premier
// plan, et persistance légère hors ligne (AsyncStorage) des lectures publiques.
import * as Application from "expo-application";
import AsyncStorage from "@react-native-async-storage/async-storage";
import NetInfo from "@react-native-community/netinfo";
import { createAsyncStoragePersister } from "@tanstack/query-async-storage-persister";
import { focusManager, onlineManager, QueryClient } from "@tanstack/react-query";
import { AppState, Platform } from "react-native";
import { ApiError } from "./api";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000, // l'API met déjà en cache 30 s
      gcTime: 24 * 60 * 60 * 1000, // nécessaire à la persistance : 24 h
      retry: (count, error) =>
        // un seul nouvel essai : un serveur injoignable doit vite laisser place à « Réessayer »
        !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 1,
      networkMode: "offlineFirst", // hors ligne : on montre le cache plutôt qu'un écran vide
    },
  },
});

export const persister = createAsyncStoragePersister({
  storage: AsyncStorage,
  key: "statpulse-query-cache",
  throttleTime: 1000,
});

/**
 * Seules les lectures publiques sont gardées hors ligne, et seulement telles qu'un lecteur
 * anonyme les voit : jamais les données du compte ni un contenu réservé aux abonnés.
 */
export const PERSISTED_ROOTS = new Set([
  "fixtures",
  "fixture",
  "prediction",
  "track-record",
  "backtest",
  "ledger-day",
  "ledger-days",
]);
const PER_VIEWER = new Set(["fixtures", "fixture", "prediction"]);

export function shouldPersist(query: { queryKey: readonly unknown[]; state: { status: string } }) {
  const root = String(query.queryKey[0]);
  if (query.state.status !== "success" || !PERSISTED_ROOTS.has(root)) return false;
  return !PER_VIEWER.has(root) || query.queryKey[query.queryKey.length - 1] === "anon";
}

/** À incrémenter quand une réponse persistée change de forme. */
export const API_SCHEMA_VERSION = 4; // 4 : reason_code dans les absences (#98)

export const persistOptions = {
  persister,
  maxAge: 24 * 60 * 60 * 1000,
  // une nouvelle version de l'app ou du schéma de l'API repart d'un cache vide (une mise à jour
  // sans nouvelle version native ne doit pas relire un ancien format)
  buster: `${Application.nativeApplicationVersion ?? "dev"}|api-${API_SCHEMA_VERSION}`,
  dehydrateOptions: { shouldDehydrateQuery: shouldPersist },
};

let wired = false;
/** Branche l'état réseau et le premier plan sur TanStack Query (une seule fois). */
export function wireQueryManagers() {
  if (wired) return;
  wired = true;
  onlineManager.setEventListener((setOnline) =>
    NetInfo.addEventListener((state) => setOnline(!!state.isConnected)),
  );
  AppState.addEventListener("change", (status) => {
    if (Platform.OS !== "web") focusManager.setFocused(status === "active");
  });
}
