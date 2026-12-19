import "../global.css";

import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { colors } from "@statpulse/ui-tokens";
import { useMessages } from "@/stores/locale";

export default function RootLayout() {
  const t = useMessages();

  return (
    <>
      <StatusBar style="light" />
      <Stack
        screenOptions={{
          title: t.title,
          headerStyle: { backgroundColor: colors.surface },
          headerTintColor: colors.foreground,
          contentStyle: { backgroundColor: colors.background },
        }}
      />
    </>
  );
}
