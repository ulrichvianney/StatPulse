// Abonnement VIP (écran complet à l'étape 3 : formules lues depuis RevenueCat).
import { router } from "expo-router";
import { Pressable, Text, View } from "react-native";
import { CloseIcon } from "@/components/icons";
import { Screen } from "@/components/screen";
import { useMessages } from "@/stores/locale";

export default function VipScreen() {
  const t = useMessages();
  return (
    <Screen>
      <View className="flex-row justify-end">
        <Pressable
          onPress={() => router.back()}
          accessibilityRole="button"
          accessibilityLabel={t.common.close}
          className="-mr-2.5 h-11 w-11 items-center justify-center"
        >
          <CloseIcon />
        </Pressable>
      </View>
      <Text accessibilityRole="header" className="font-display text-4xl text-foreground">
        StatPulse VIP
      </Text>
    </Screen>
  );
}
