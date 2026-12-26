// Matchs du jour (socle : liste et états ; les cartes complètes arrivent à l'étape 2).
import { Text, View } from "react-native";
import { AppHeader } from "@/components/app-header";
import { Screen } from "@/components/screen";
import { EmptyState, ErrorState, SkeletonList } from "@/components/states";
import { localIsoDay, longDay } from "@/lib/format";
import { useFixtures } from "@/lib/queries";
import { useLocale, useMessages } from "@/stores/locale";
import { useMetaStore } from "@/stores/meta";

export default function MatchesScreen() {
  const t = useMessages();
  const locale = useLocale();
  const appNow = useMetaStore((s) => s.now);
  const metaReady = useMetaStore((s) => s.hydrated);
  const day = appNow ? new Date(appNow) : new Date();
  // jour de l'app (simulé en démo) : on attend la dernière `meta` connue avant de demander
  const query = useFixtures(localIsoDay(day), metaReady);

  return (
    <Screen refreshing={query.isRefetching} onRefresh={() => query.refetch()}>
      <AppHeader />
      <View>
        <Text className="font-body text-md text-muted">{longDay(day, locale)}</Text>
        <Text accessibilityRole="header" className="mt-1 font-display text-3xl text-foreground">
          {t.matches.title}
        </Text>
      </View>
      {!metaReady || query.isPending ? (
        <SkeletonList />
      ) : query.isError && !query.data ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : query.data && query.data.data.length === 0 ? (
        <EmptyState message={t.matches.empty} />
      ) : (
        query.data?.data.map((f) => (
          <View key={f.id} className="rounded-card border border-border bg-surface p-4">
            <Text className="font-display-semibold text-xl text-foreground">
              {f.home.name} – {f.away.name}
            </Text>
          </View>
        ))
      )}
      <Text className="text-center font-body text-xs text-faint">{t.common.legalShort}</Text>
    </Screen>
  );
}
