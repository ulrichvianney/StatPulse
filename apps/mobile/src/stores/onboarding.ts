import AsyncStorage from "@react-native-async-storage/async-storage";
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

/** Premier lancement : les 3 écrans d'accueil ne s'affichent qu'une fois. */
type OnboardingState = {
  done: boolean;
  hydrated: boolean;
  finish: () => void;
};

export const useOnboardingStore = create<OnboardingState>()(
  persist(
    (set) => ({
      done: false,
      hydrated: false,
      finish: () => set({ done: true }),
    }),
    {
      name: "statpulse-onboarding",
      storage: createJSONStorage(() => AsyncStorage),
      partialize: (s) => ({ done: s.done }),
      onRehydrateStorage: () => () => useOnboardingStore.setState({ hydrated: true }),
    },
  ),
);
