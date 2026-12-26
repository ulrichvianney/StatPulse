// Premier lancement : ce que montre StatPulse, ce qu'il ne fait pas, jeu responsable. Ensuite,
// accès direct à l'app, sans compte.
import { router } from "expo-router";
import { useState } from "react";
import { Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { ChartIcon, CheckIcon, PulseIcon } from "@/components/icons";
import { Screen } from "@/components/screen";
import { fill } from "@/lib/messages";
import { useMessages } from "@/stores/locale";
import { useOnboardingStore } from "@/stores/onboarding";

const PAGES = ["what", "limits", "responsible"] as const;
const ICONS = { what: PulseIcon, limits: ChartIcon, responsible: CheckIcon };

export default function OnboardingScreen() {
  const t = useMessages();
  const finish = useOnboardingStore((s) => s.finish);
  const [index, setIndex] = useState(0);
  const key = PAGES[index];
  const page = t.onboarding.pages[key];
  const Icon = ICONS[key];
  const last = index === PAGES.length - 1;

  const done = () => {
    finish();
    router.replace("/");
  };

  return (
    <Screen edges={["top", "bottom"]}>
      <View className="flex-row justify-end">
        {!last ? (
          <Pressable onPress={done} accessibilityRole="button" testID="onboarding-skip" className="min-h-11 justify-center px-2">
            <Text className="font-body-semibold text-md text-muted">{t.onboarding.skip}</Text>
          </Pressable>
        ) : (
          <View className="min-h-11" />
        )}
      </View>
      <View className="mt-10 gap-6" testID={`onboarding-${key}`}>
        <View className="h-16 w-16 items-center justify-center rounded-card bg-primary-soft">
          <Icon size={32} color={colors.primary} />
        </View>
        <Text accessibilityRole="header" className="font-display text-4xl text-foreground">
          {page.title}
        </Text>
        <Text className="font-body text-lg text-soft">{page.body}</Text>
      </View>
      <View
        className="mt-8 flex-row gap-2"
        accessible
        accessibilityLabel={fill(t.onboarding.step, { n: index + 1, total: PAGES.length })}
      >
        {PAGES.map((p, i) => (
          <View key={p} className={`h-1.5 flex-1 rounded-bar ${i <= index ? "bg-primary" : "bg-raised"}`} />
        ))}
      </View>
      <Pressable
        onPress={() => (last ? done() : setIndex(index + 1))}
        accessibilityRole="button"
        testID="onboarding-next"
        className="mt-4 min-h-12 items-center justify-center rounded-pill bg-primary active:opacity-80"
      >
        <Text className="font-body-bold text-base text-on-primary">
          {last ? t.onboarding.start : t.onboarding.next}
        </Text>
      </Pressable>
    </Screen>
  );
}
