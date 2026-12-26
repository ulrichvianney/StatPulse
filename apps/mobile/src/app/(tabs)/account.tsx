import { Pressable, Text, View } from "react-native";
import { Screen } from "@/components/screen";
import { useLocale, useLocaleStore, useMessages } from "@/stores/locale";

export default function AccountScreen() {
  const t = useMessages();
  const locale = useLocale();
  const toggle = useLocaleStore((s) => s.toggleLocale);
  return (
    <Screen>
      <Text accessibilityRole="header" className="font-display text-3xl text-foreground">
        {t.account.title}
      </Text>
      <View className="flex-row items-center justify-between rounded-card border border-border bg-surface p-4">
        <Text className="font-body-semibold text-base text-foreground">{t.account.language}</Text>
        <Pressable
          onPress={toggle}
          accessibilityRole="button"
          accessibilityLabel={t.account.switchLanguage}
          className="min-h-11 min-w-11 items-center justify-center rounded-md border border-border px-3 active:bg-raised"
        >
          <Text className="font-body-semibold text-md text-foreground">{locale === "fr" ? "EN" : "FR"}</Text>
        </Pressable>
      </View>
    </Screen>
  );
}
