// Carte d'un match de la liste (maquette `Main`). Les probabilités ne sont affichées que si
// l'API les envoie ; sinon un cadenas, jamais une valeur inventée. Les lecteurs d'écran lisent
// la carte d'un seul tenant (`cardLabel`) : compétition et heure, accès, équipes ou score,
// probabilités, confiance.
import { Link } from "expo-router";
import { Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { percent, time } from "@/lib/format";
import { competitionName, FINISHED, type FixtureSummary } from "@/lib/matches";
import { fill, type Locale, type Messages } from "@/lib/messages";
import { useLocale, useMessages } from "@/stores/locale";
import { LockIcon } from "./icons";
import { ProbabilityBar, probabilitiesLabel } from "./probability-bar";
import { TeamLogo } from "./team-logo";

export function cardLabel(fixture: FixtureSummary, t: Messages, locale: Locale): string {
  const pred = fixture.prediction;
  const p = pred?.probabilities;
  const home = fixture.home.name;
  const away = fixture.away.name;
  const finished = FINISHED.has(fixture.status) && fixture.score;
  return [
    `${competitionName(fixture.competition.name, locale)}, ${time(fixture.kickoff_at, locale)}`,
    pred ? (pred.access === "discovery" ? t.matches.freeAnalysis : t.matches.vip) : null,
    finished
      ? fill(t.matches.finalScore, { home, away, sh: fixture.score!.home, sa: fixture.score!.away })
      : fill(t.matches.versus, { home, away }),
    p
      ? probabilitiesLabel(t.matches.probabilitiesLabel, home, away, p, locale)
      : pred?.locked
        ? t.matches.lockedProbabilities
        : t.matches.noPrediction,
    p && pred?.confidence ? fill(t.matches.confidenceLine, { level: t.matches.confidence[pred.confidence] }) : null,
  ]
    .filter(Boolean)
    .join(". ");
}

const CONFIDENCE_DOT = { high: "bg-confidence-high", medium: "bg-confidence-medium", low: "bg-confidence-low" };

export function AccessBadge({ access }: { access: "discovery" | "vip" }) {
  const t = useMessages();
  return access === "discovery" ? (
    <Text className="rounded-sm bg-primary-soft px-2 py-0.5 font-body-semibold text-xs text-primary" testID="access-discovery">
      {t.matches.freeAnalysis}
    </Text>
  ) : (
    <Text className="rounded-sm border border-border-strong px-2 py-0.5 font-body-semibold text-xs text-soft" testID="access-vip">
      {t.matches.vip}
    </Text>
  );
}

export function MatchCard({ fixture }: { fixture: FixtureSummary }) {
  const t = useMessages();
  const locale = useLocale();
  const pred = fixture.prediction;
  const p = pred?.probabilities;
  const finished = FINISHED.has(fixture.status) && fixture.score;
  return (
    <Link href={{ pathname: "/match/[id]", params: { id: String(fixture.id) } }} asChild>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={cardLabel(fixture, t, locale)}
        accessibilityHint={t.matches.openMatch}
        testID={`match-${fixture.id}`}
        className="gap-3 rounded-card border border-border bg-surface p-4 active:opacity-80"
      >
        {/* texte agrandi : rien n'est tronqué, les noms longs passent à la ligne */}
        <View className="flex-row flex-wrap items-center justify-between gap-2">
          <Text className="shrink font-body-medium text-sm text-muted">
            {competitionName(fixture.competition.name, locale)} · {time(fixture.kickoff_at, locale)}
          </Text>
          {pred ? <AccessBadge access={pred.access} /> : null}
        </View>
        <View className="flex-row items-center gap-2">
          <View className="flex-1 flex-row items-center gap-2">
            <TeamLogo team={fixture.home} />
            <Text className="shrink font-display-semibold text-lg text-foreground">{fixture.home.name}</Text>
          </View>
          {finished ? (
            <Text className="font-display text-lg text-foreground">
              {fixture.score!.home} – {fixture.score!.away}
            </Text>
          ) : (
            <Text className="font-body text-sm text-subtle">{t.common.vs}</Text>
          )}
          <View className="flex-1 flex-row-reverse items-center gap-2">
            <TeamLogo team={fixture.away} />
            <Text className="shrink text-right font-display-semibold text-lg text-foreground">{fixture.away.name}</Text>
          </View>
        </View>
        {p ? (
          <View className="gap-2">
            <ProbabilityBar p={p} home={fixture.home.name} away={fixture.away.name} decorative />
            <View className="flex-row justify-between" importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
              <Outcome value={percent(p.home, locale)} label={t.matches.home} />
              <Outcome value={percent(p.draw, locale)} label={t.matches.draw} center />
              <Outcome value={percent(p.away, locale)} label={t.matches.away} right />
            </View>
            {pred?.confidence ? (
              <View className="flex-row items-center gap-2">
                <View className={`h-2 w-2 rounded-full ${CONFIDENCE_DOT[pred.confidence]}`} />
                <Text className="font-body text-sm text-muted">
                  {fill(t.matches.confidenceLine, { level: t.matches.confidence[pred.confidence] })}
                </Text>
              </View>
            ) : null}
          </View>
        ) : pred?.locked ? (
          <View className="flex-row items-center gap-2 rounded-md border border-dashed border-border-strong px-3 py-2">
            <LockIcon size={16} color={colors.muted} />
            <Text className="flex-1 font-body text-sm text-muted">{t.matches.lockedProbabilities}</Text>
          </View>
        ) : (
          <Text className="font-body text-sm text-faint">{t.matches.noPrediction}</Text>
        )}
      </Pressable>
    </Link>
  );
}

function Outcome({ value, label, center, right }: { value: string; label: string; center?: boolean; right?: boolean }) {
  return (
    <View className={center ? "items-center" : right ? "items-end" : "items-start"}>
      <Text className="font-display-semibold text-base text-foreground">{value}</Text>
      <Text className="font-body text-xs text-faint">{label}</Text>
    </View>
  );
}
