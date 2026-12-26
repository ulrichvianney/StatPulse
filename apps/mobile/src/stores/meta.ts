import { create } from "zustand";

/** Dernière enveloppe `meta` reçue de l'API : mode (normal / démo) et heure de l'application. */
type MetaState = {
  mode: "normal" | "demo" | null;
  now: string | null;
  setMeta: (meta: { mode: "normal" | "demo"; now: string }) => void;
};

export const useMetaStore = create<MetaState>()((set) => ({
  mode: null,
  now: null,
  setMeta: ({ mode, now }) => set({ mode, now }),
}));
