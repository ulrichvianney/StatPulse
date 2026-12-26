// TanStack Query : cache, reprise après coupure (NetInfo), relecture au retour au premier
// plan, et persistance légère hors ligne (AsyncStorage) des lectures publiques.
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
        !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 2,
      networkMode: "offlineFirst", // hors ligne : on montre le cache plutôt qu'un écran vide
    },
  },
});

export const persister = createAsyncStoragePersister({
  storage: AsyncStorage,
  key: "statpulse-query-cache",
  throttleTime: 1000,
});

/** Seules les lectures publiques sont gardées hors ligne (jamais les données du compte). */
export const PERSISTED_ROOTS = new Set(["fixtures", "fixture", "prediction", "track-record", "backtest", "ledger-day"]);
export const persistOptions = {
  persister,
  maxAge: 24 * 60 * 60 * 1000,
  dehydrateOptions: {
    shouldDehydrateQuery: (query: { queryKey: readonly unknown[]; state: { status: string } }) =>
      query.state.status === "success" && PERSISTED_ROOTS.has(String(query.queryKey[0])),
  },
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
