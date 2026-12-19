import { create } from "zustand";
import { defaultLocale, messages, type Locale } from "../lib/messages";

type LocaleState = {
  locale: Locale;
  toggleLocale: () => void;
};

export const useLocaleStore = create<LocaleState>()((set) => ({
  locale: defaultLocale,
  toggleLocale: () => set((state) => ({ locale: state.locale === "fr" ? "en" : "fr" })),
}));

/** Messages dans la langue courante. */
export const useMessages = () => messages[useLocaleStore((state) => state.locale)];
