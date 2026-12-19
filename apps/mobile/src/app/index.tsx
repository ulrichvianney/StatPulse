import { useEffect, useState } from "react";
import { ActivityIndicator, StyleSheet, Text, View } from "react-native";
import { colors, spacing, typography } from "@statpulse/ui-tokens";
import type { components } from "@statpulse/api-client";
import { api } from "@/lib/api";
import { defaultLocale, messages } from "@/lib/messages";

type Health = components["schemas"]["HealthResponse"];
const t = messages[defaultLocale];

export default function HomeScreen() {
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
    <View style={styles.container}>
      <Text style={styles.title}>{t.title}</Text>
      <Text style={styles.muted}>{t.tagline}</Text>
      {failed ? (
        <Text style={[styles.text, { color: colors.danger }]}>{t.unreachable}</Text>
      ) : health ? (
        <View style={styles.card}>
          <Text style={styles.text}>
            {t.apiStatus} : {health.status}
          </Text>
          <Text style={styles.text}>
            {t.version} : {health.version}
          </Text>
          <Text style={styles.text}>
            {t.database} : {health.database}
          </Text>
        </View>
      ) : (
        <ActivityIndicator color={colors.primary} accessibilityLabel={t.loading} />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, padding: spacing.lg, gap: spacing.md },
  title: { color: colors.text, fontSize: typography.size.xl, fontWeight: "700" },
  muted: { color: colors.textMuted, fontSize: typography.size.md },
  text: { color: colors.text, fontSize: typography.size.md },
  card: {
    backgroundColor: colors.surface,
    borderColor: colors.border,
    borderWidth: 1,
    borderRadius: 12,
    padding: spacing.md,
    gap: spacing.sm,
  },
});
