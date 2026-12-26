// Contenu verrouillé : un cadenas et un bouton vers l'abonnement, sans aucune valeur factice.
import { Link } from "expo-router";
import { Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { useMessages } from "@/stores/locale";
import { LockIcon } from "./icons";

export function LockedCard({ title, body }: { title?: string; body?: string }) {
  const t = useMessages();
  return (
    <View
      testID="locked-card"
      className="items-center gap-3 rounded-card border border-dashed border-border-strong bg-surface px-4 py-6"
    >
      <View className="h-11 w-11 items-center justify-center rounded-full bg-primary-soft">
        <LockIcon color={colors.primary} />
      </View>
      <Text className="text-center font-display-semibold text-lg text-foreground">
        {title ?? t.match.lockedTitle}
      </Text>
      <Text className="text-center font-body text-base text-muted">{body ?? t.match.lockedBody}</Text>
      <Link href="/vip" asChild>
        <Pressable
          accessibilityRole="button"
          className="min-h-11 items-center justify-center rounded-pill bg-primary px-5 active:opacity-80"
        >
          <Text className="font-body-bold text-md text-on-primary">{t.match.unlock}</Text>
        </Pressable>
      </Link>
    </View>
  );
}
