// En-tête des onglets : logo, et accès au VIP (comme la maquette `Main`).
import { Link } from "expo-router";
import { Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { useMessages } from "@/stores/locale";
import { PulseIcon } from "./icons";

export function AppHeader({ showVip = true }: { showVip?: boolean }) {
  const t = useMessages();
  return (
    <View className="flex-row items-center justify-between">
      <View className="flex-row items-center gap-2" accessible accessibilityRole="header" accessibilityLabel={t.appName}>
        <PulseIcon color={colors.primary} />
        <Text className="font-display text-lg text-foreground">{t.appName}</Text>
      </View>
      {showVip ? (
        <Link href="/vip" asChild>
          <Pressable
            accessibilityRole="button"
            testID="vip-cta"
            className="min-h-11 flex-row items-center rounded-pill bg-primary px-4 active:opacity-80"
          >
            <Text className="font-body-bold text-md text-on-primary">{t.common.becomeVip}</Text>
          </Pressable>
        </Link>
      ) : null}
    </View>
  );
}
