import "../global.css";

import {
  Inter_400Regular,
  Inter_500Medium,
  Inter_600SemiBold,
  Inter_700Bold,
  useFonts,
} from "@expo-google-fonts/inter";
import { SpaceGrotesk_600SemiBold, SpaceGrotesk_700Bold } from "@expo-google-fonts/space-grotesk";
import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { SplashScreen, Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect } from "react";
import { colors } from "@statpulse/ui-tokens";
import { useNotificationRouting } from "@/lib/notifications";
import { usePurchasesSync } from "@/lib/purchases";
import { persistOptions, queryClient, wireQueryManagers } from "@/lib/query";
import { restoreSession } from "@/lib/session";

SplashScreen.preventAutoHideAsync().catch(() => undefined);
wireQueryManagers();
void restoreSession();

export default function RootLayout() {
  const [loaded, failed] = useFonts({
    Inter_400Regular,
    Inter_500Medium,
    Inter_600SemiBold,
    Inter_700Bold,
    SpaceGrotesk_600SemiBold,
    SpaceGrotesk_700Bold,
  });

  useNotificationRouting();
  usePurchasesSync();

  useEffect(() => {
    if (loaded || failed) SplashScreen.hideAsync().catch(() => undefined);
  }, [loaded, failed]);

  if (!loaded && !failed) return null; // l'écran de démarrage reste affiché

  return (
    <PersistQueryClientProvider client={queryClient} persistOptions={persistOptions}>
      <StatusBar style="light" />
      <Stack
        screenOptions={{
          headerShown: false,
          contentStyle: { backgroundColor: colors.background },
        }}
      >
        <Stack.Screen name="(tabs)" />
        <Stack.Screen name="onboarding" options={{ gestureEnabled: false }} />
        <Stack.Screen name="match/[id]" />
        <Stack.Screen name="info/[page]" />
        <Stack.Screen name="feedback" />
        <Stack.Screen name="vip" options={{ presentation: "modal" }} />
      </Stack>
    </PersistQueryClientProvider>
  );
}
