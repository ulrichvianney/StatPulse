// Trois onglets : Matchs, Track record, Compte. Le VIP s'ouvre depuis l'en-tête et les contenus
// verrouillés (pas d'onglet dédié).
import { Redirect } from "expo-router";
import { Tabs } from "expo-router/tabs";
import { colors, fonts } from "@statpulse/ui-tokens";
import { ChartIcon, MatchesIcon, UserIcon } from "@/components/icons";
import { useMessages } from "@/stores/locale";
import { useOnboardingStore } from "@/stores/onboarding";

export default function TabsLayout() {
  const t = useMessages();
  const { done, hydrated } = useOnboardingStore();
  if (!hydrated) return null;
  if (!done) return <Redirect href="/onboarding" />;
  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: colors.primary,
        tabBarInactiveTintColor: colors.muted,
        tabBarStyle: { backgroundColor: colors.nav, borderTopColor: colors.border, minHeight: 64 },
        tabBarLabelStyle: { fontFamily: fonts.bodySemibold, fontSize: 11 },
        sceneStyle: { backgroundColor: colors.background },
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: t.tabs.matches,
          tabBarButtonTestID: "tab-matches",
          tabBarIcon: ({ color }) => <MatchesIcon color={String(color)} />,
        }}
      />
      <Tabs.Screen
        name="track-record"
        options={{
          title: t.tabs.trackRecord,
          tabBarButtonTestID: "tab-track-record",
          tabBarIcon: ({ color }) => <ChartIcon color={String(color)} />,
        }}
      />
      <Tabs.Screen
        name="account"
        options={{
          title: t.tabs.account,
          tabBarButtonTestID: "tab-account",
          tabBarIcon: ({ color }) => <UserIcon color={String(color)} />,
        }}
      />
    </Tabs>
  );
}
