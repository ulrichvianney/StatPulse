import { useEffect, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import type { components } from "@statpulse/api-client";
import { api } from "@/lib/api";
import { useLocaleStore, useMessages } from "@/stores/locale";

type Health = components["schemas"]["HealthResponse"];

export default function HomeScreen() {
  const { locale, toggleLocale } = useLocaleStore();
  const t = useMessages();
  const [health, setHealth] = useState<Health | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    api
      .GET("/health")
      .then(({ data }) => {
        if (cancelled) return;
        if (data) setHealth(data);
        else setFailed(true);
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <View className="flex-1 gap-4 bg-background p-6">
      <View className="flex-row items-start justify-between gap-4">
        <View className="flex-1">
          <Text className="text-xl font-bold text-foreground">{t.title}</Text>
          <Text className="text-md text-muted">{t.tagline}</Text>
        </View>
        <Pressable
          onPress={toggleLocale}
          accessibilityRole="button"
          accessibilityLabel={t.switchLanguage}
          className="min-h-11 min-w-11 items-center justify-center rounded-sm border border-border active:bg-surface"
        >
          <Text className="text-sm text-foreground">{locale === "fr" ? "EN" : "FR"}</Text>
        </Pressable>
      </View>
      {failed ? (
        <Text className="text-md text-danger">{t.unreachable}</Text>
      ) : health ? (
        <View className="gap-2 rounded-md border border-border bg-surface p-4">
          <Row label={t.apiStatus} value={health.status} />
          <Row label={t.version} value={health.version} />
          <Row label={t.database} value={health.database} />
        </View>
      ) : (
        <ActivityIndicator color={colors.primary} accessibilityLabel={t.loading} />
      )}
    </View>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <View className="flex-row justify-between gap-4">
      <Text className="text-md text-muted">{label}</Text>
      <Text className="text-md font-medium text-foreground">{value}</Text>
    </View>
  );
}
