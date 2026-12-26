// État partagé du back-office (Zustand, ADR 0002) : session courante et langue. Le jeton CSRF
// vit en mémoire seulement (il est relu par /me après un rechargement).
import { create } from "zustand";
import type { components } from "@statpulse/api-client";
import type { AdminLocale } from "@/lib/admin-messages";

export type AdminMe = components["schemas"]["AdminMe"];

type AdminState = {
  me: AdminMe | null;
  locale: AdminLocale;
  setMe: (me: AdminMe | null) => void;
  setLocale: (locale: AdminLocale) => void;
};

export const useAdmin = create<AdminState>((set) => ({
  me: null,
  locale: "fr",
  setMe: (me) => set({ me }),
  setLocale: (locale) => set({ locale }),
}));
