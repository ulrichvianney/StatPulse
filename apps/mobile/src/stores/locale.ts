import AsyncStorage from "@react-native-async-storage/async-storage";
import { getLocales } from "expo-localization";
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import { defaultLocale, messages, type Locale } from "../lib/messages";

/** Langue de l'appareil si elle est prise en charge, sinon le français. */
export function deviceLocale(): Locale {
  try {
    const code = getLocales()[0]?.languageCode;
    return code === "en" || code === "fr" ? code : defaultLocale;
  } catch {
    return defaultLocale;
  }
}

type LocaleState = {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  toggleLocale: () => void;
};

export const useLocaleStore = create<LocaleState>()(
  persist(
    (set) => ({
      locale: deviceLocale(),
      setLocale: (locale) => set({ locale }),
      toggleLocale: () => set((state) => ({ locale: state.locale === "fr" ? "en" : "fr" })),
    }),
    { name: "statpulse-locale", storage: createJSONStorage(() => AsyncStorage) },
  ),
);

/** Messages dans la langue courante. */
export const useMessages = () => messages[useLocaleStore((state) => state.locale)];
export const useLocale = () => useLocaleStore((state) => state.locale);
