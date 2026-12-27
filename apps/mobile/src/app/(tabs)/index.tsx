// Matchs du jour (maquette `Main`) : date, barre des jours et calendrier (#85), puces de
// compétitions, bandeau d'info, cartes. Le jour par défaut est celui de l'heure de l'app
// (simulée en démo).
import { useMemo, useState } from "react";
import { Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { AppHeader } from "@/components/app-header";
import { CalendarSheet } from "@/components/calendar-sheet";
import { Chips } from "@/components/chips";
import { DayStrip } from "@/components/day-strip";
import { ClockIcon } from "@/components/icons";
import { MatchCard } from "@/components/match-card";
import { Screen } from "@/components/screen";
import { EmptyState, ErrorState, SkeletonList } from "@/components/states";
import { localIsoDay, longDay } from "@/lib/format";
import { competitionName, competitionsOf, dayDate, dayOffset, shiftDay } from "@/lib/matches";
import { useAppConfig, useFixtures } from "@/lib/queries";
import { useLocale, useMessages } from "@/stores/locale";
import { useMetaStore } from "@/stores/meta";

const ALL = 0;

export default function MatchesScreen() {
  const t = useMessages();
  const locale = useLocale();
  const appNow = useMetaStore((s) => s.now);
  const mode = useMetaStore((s) => s.mode);
  const metaReady = useMetaStore((s) => s.hydrated);
  // en démo, le jour simulé ; sinon l'horloge de l'appareil (la `meta` gardée peut dater de la veille)
  const today = localIsoDay(mode === "demo" && appNow ? new Date(appNow) : new Date());
  // décalage par rapport à aujourd'hui : le jour choisi suit le passage à minuit (et l'horloge démo)
  const [offset, setOffset] = useState(0);
  const day = shiftDay(today, offset);
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [competition, setCompetition] = useState<number>(ALL);
  // jour de l'app (simulé en démo) : on attend la dernière `meta` connue avant de demander
  const query = useFixtures(day, metaReady);
  const appConfig = useAppConfig();
  const fixtures = useMemo(() => query.data?.data ?? [], [query.data]);
  const competitions = useMemo(() => competitionsOf(fixtures), [fixtures]);
  // la compétition choisie peut disparaître (changement de jour, rafraîchissement) : retour à « Tous »
  const effective = competitions.some((c) => c.id === competition) ? competition : ALL;
  const shown = effective === ALL ? fixtures : fixtures.filter((f) => f.competition.id === effective);
  const relative = dayOffset(day, today);
  const relativeLabel =
    relative === 0 ? t.matches.today : relative === -1 ? t.matches.yesterday : relative === 1 ? t.matches.tomorrow : null;

  const choose = (next: string) => {
    setOffset(dayOffset(next, today));
    setCompetition(ALL);
  };

  return (
    <Screen refreshing={query.isRefetching} onRefresh={() => query.refetch()}>
      <AppHeader />
      <View>
        <Text className="font-body text-md text-muted" testID="matches-day">
          {relativeLabel ? `${relativeLabel} · ` : ""}
          {longDay(dayDate(day), locale, "UTC")}
        </Text>
        <Text accessibilityRole="header" className="mt-1 font-display text-3xl text-foreground">
          {t.matches.title}
        </Text>
      </View>
      <DayStrip day={day} today={today} onSelect={choose} onOpenCalendar={() => setCalendarOpen(true)} />
      {offset !== 0 ? (
        <Pressable
          onPress={() => choose(today)}
          accessibilityRole="button"
          accessibilityLabel={t.days.backToToday}
          testID="back-to-today"
          className="min-h-11 self-start justify-center"
        >
          <Text className="font-body-semibold text-md text-primary">{t.days.backToToday}</Text>
        </Pressable>
      ) : null}
      {calendarOpen ? (
        <CalendarSheet visible day={day} today={today} onSelect={choose} onClose={() => setCalendarOpen(false)} />
      ) : null}
      {competitions.length > 1 ? (
        <Chips
          label={t.matches.competitionsLabel}
          options={[
            { value: ALL, label: t.matches.all },
            ...competitions.map((c) => ({ value: c.id, label: competitionName(c.name, locale) })),
          ]}
          selected={effective}
          onSelect={setCompetition}
        />
      ) : null}
      <View className="flex-row items-center gap-2 rounded-md border border-border bg-surface px-3 py-2.5">
        <ClockIcon size={16} color={colors.muted} />
        <Text className="flex-1 font-body text-sm text-muted">{appConfig.data?.data.official_lineups ? t.matches.recalcInfoLineups : t.matches.recalcInfo}</Text>
      </View>
      {!metaReady || query.isPending ? (
        <SkeletonList />
      ) : query.isError && !query.data ? (
        <ErrorState error={query.error} onRetry={() => query.refetch()} />
      ) : shown.length === 0 ? (
        <EmptyState message={effective === ALL ? t.matches.empty : t.matches.emptyCompetition} />
      ) : (
        shown.map((f) => <MatchCard key={f.id} fixture={f} />)
      )}
      <Text className="text-center font-body text-xs text-faint">{t.common.legalShort}</Text>
    </Screen>
  );
}
