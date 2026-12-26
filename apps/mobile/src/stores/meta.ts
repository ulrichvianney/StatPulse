import AsyncStorage from "@react-native-async-storage/async-storage";
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

/**
 * Dernière enveloppe `meta` reçue de l'API : mode (normal / démo) et heure de l'application.
 * Gardée sur l'appareil : au relancement (même hors ligne), le bandeau démo et le jour simulé
 * sont connus avant la première réponse.
 */
type MetaState = {
  mode: "normal" | "demo" | null;
  now: string | null;
  hydrated: boolean;
  setMeta: (meta: { mode: "normal" | "demo"; now: string }) => void;
};

export const useMetaStore = create<MetaState>()(
  persist(
    (set) => ({
      mode: null,
      now: null,
      hydrated: false,
      setMeta: ({ mode, now }) => set({ mode, now }),
    }),
    {
      name: "statpulse-meta",
      storage: createJSONStorage(() => AsyncStorage),
      partialize: (s) => ({ mode: s.mode, now: s.now }),
      onRehydrateStorage: () => () => useMetaStore.setState({ hydrated: true }),
    },
  ),
);
