import "../global.css";

import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { colors } from "@statpulse/ui-tokens";

export default function RootLayout() {
  return (
    <>
      <StatusBar style="light" />
      <Stack
        screenOptions={{
          headerStyle: { backgroundColor: colors.surface },
          headerTintColor: colors.foreground,
          contentStyle: { backgroundColor: colors.background },
        }}
      />
    </>
  );
}
