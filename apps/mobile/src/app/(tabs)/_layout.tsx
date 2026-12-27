// Trois onglets : Matchs, Track record, Compte. Le VIP s'ouvre depuis l'en-tête et les contenus
// verrouillés (pas d'onglet dédié).
import { Redirect } from "expo-router";
import { Tabs } from "expo-router/tabs";
import { Platform } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { ChartIcon, MatchesIcon, UserIcon } from "@/components/icons";
import { TabLabel } from "@/components/tab-label";
import { fill } from "@/lib/messages";
import { useMessages } from "@/stores/locale";
import { useOnboardingStore } from "@/stores/onboarding";

const TAB_COUNT = 3;

export default function TabsLayout() {
  const t = useMessages();
  const { done, hydrated } = useOnboardingStore();
  if (!hydrated) return null;
  if (!done) return <Redirect href="/onboarding" />;
  // VoiceOver : la barre ne compose « onglet, 1 sur 3 » que pour un libellé texte (et en anglais) ;
  // avec le nôtre, on le donne, traduit. TalkBack lit le rôle d'onglet lui-même.
  const spoken = (label: string, n: number) =>
    Platform.OS === "ios" ? fill(t.tabs.spoken, { label, n, total: TAB_COUNT }) : undefined;
  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: colors.primary,
        tabBarInactiveTintColor: colors.muted,
        tabBarStyle: { backgroundColor: colors.nav, borderTopColor: colors.border, minHeight: 64 },
        tabBarLabel: ({ focused, children }) => <TabLabel focused={focused}>{children}</TabLabel>,
        sceneStyle: { backgroundColor: colors.background },
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: t.tabs.matches,
          tabBarAccessibilityLabel: spoken(t.tabs.matches, 1),
          tabBarButtonTestID: "tab-matches",
          tabBarIcon: ({ color }) => <MatchesIcon color={String(color)} />,
        }}
      />
      <Tabs.Screen
        name="track-record"
        options={{
          title: t.tabs.trackRecord,
          tabBarAccessibilityLabel: spoken(t.tabs.trackRecord, 2),
          tabBarButtonTestID: "tab-track-record",
          tabBarIcon: ({ color }) => <ChartIcon color={String(color)} />,
        }}
      />
      <Tabs.Screen
        name="account"
        options={{
          title: t.tabs.account,
          tabBarAccessibilityLabel: spoken(t.tabs.account, 3),
          tabBarButtonTestID: "tab-account",
          tabBarIcon: ({ color }) => <UserIcon color={String(color)} />,
        }}
      />
    </Tabs>
  );
}
