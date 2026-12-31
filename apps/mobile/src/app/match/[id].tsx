// Fiche match (maquette `Match`). Le contenu du pronostic n'est affiché que si l'API l'envoie
// (VIP, ou match découverte) ; sinon une carte verrouillée. La ligne du journal (date, empreinte)
// est publique : elle prouve que le pronostic existait avant le coup d'envoi.
import { router, useLocalSearchParams } from "expo-router";
import { useState } from "react";
import { Pressable, Text, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { BackIcon, LockIcon } from "@/components/icons";
import { LockedCard } from "@/components/locked";
import { AccessBadge } from "@/components/match-card";
import { Segmented } from "@/components/chips";
import { FollowButton } from "@/components/follow-button";
import { widthClass } from "@/components/probability-bar";
import { Screen } from "@/components/screen";
import { EmptyState, ErrorState, LoadingNote, SkeletonCard, SkeletonList } from "@/components/states";
import { TeamLogo } from "@/components/team-logo";
import { ApiError } from "@/lib/api";
import { decimal, percent, shortDateTime, shortHash, time } from "@/lib/format";
import {
  absenceReason,
  competitionName,
  FINISHED,
  type FixtureDetail,
  playerImpacts,
  type Prediction,
  qualityNotes,
  signedPoints,
  spokenPoints,
} from "@/lib/matches";
import { fill } from "@/lib/messages";
import { useFixture, usePrediction } from "@/lib/queries";
import { useLocale, useMessages } from "@/stores/locale";

type Tab = "probabilities" | "why" | "absences";

export default function MatchScreen() {
  const t = useMessages();
  const { id } = useLocalSearchParams<{ id: string }>();
  const fixtureId = Number(id);
  const fixture = useFixture(fixtureId);
  const hasPrediction = Boolean(fixture.data?.data.prediction);
  const prediction = usePrediction(fixtureId, hasPrediction);
  const [tab, setTab] = useState<Tab>("probabilities");

  const refresh = () => {
    fixture.refetch();
    if (hasPrediction) prediction.refetch();
  };

  return (
    <Screen refreshing={fixture.isRefetching || prediction.isRefetching} onRefresh={refresh}>
      <Pressable
        onPress={() => (router.canGoBack() ? router.back() : router.replace("/"))}
        accessibilityRole="button"
        accessibilityLabel={t.common.back}
        className="-ml-2.5 h-11 w-11 items-center justify-center"
      >
        <BackIcon />
      </Pressable>
      {fixture.isPending ? (
        <SkeletonList count={2} />
      ) : fixture.isError && !fixture.data ? (
        fixture.error instanceof ApiError && fixture.error.status === 404 ? (
          <EmptyState message={t.match.notFound} />
        ) : (
          <ErrorState error={fixture.error} onRetry={refresh} />
        )
      ) : fixture.data ? (
        <>
          <Header fixture={fixture.data.data} prediction={prediction.data?.data} />
          {fixture.data.data.status === "NS" ? <FollowButton fixtureId={fixtureId} /> : null}
          {!hasPrediction ? (
            <>
              <EmptyState message={t.match.noPrediction} />
              <Absences fixture={fixture.data.data} prediction={undefined} />
            </>
          ) : prediction.isPending ? (
            <View className="gap-3">
              <LoadingNote />
              <SkeletonCard lines={4} />
            </View>
          ) : prediction.isError && !prediction.data ? (
            <ErrorState error={prediction.error} onRetry={refresh} />
          ) : prediction.data ? (
            <Body fixture={fixture.data.data} prediction={prediction.data.data} tab={tab} setTab={setTab} />
          ) : null}
        </>
      ) : null}
    </Screen>
  );
}

function Header({ fixture, prediction }: { fixture: FixtureDetail; prediction?: Prediction }) {
  const t = useMessages();
  const locale = useLocale();
  const score = prediction && !prediction.locked ? prediction.most_likely_score : undefined;
  const finished = FINISHED.has(fixture.status) && fixture.score;
  return (
    <View className="gap-4">
      <View className="flex-row items-center justify-between gap-2">
        <Text className="flex-1 font-body-medium text-md text-muted">
          {competitionName(fixture.competition.name, locale)} · {time(fixture.kickoff_at, locale)}
        </Text>
        {fixture.prediction ? <AccessBadge access={fixture.prediction.access} /> : null}
      </View>
      <View className="flex-row items-start">
        <TeamBlock team={fixture.home} form={fixture.home_detail.form} />
        <View className="w-28 items-center gap-1 pt-2">
          {/* score sur une ligne : réduit pour tenir dans la colonne quand le texte est agrandi */}
          {finished ? (
            <Text
              className="font-display text-4xl text-foreground"
              numberOfLines={1}
              adjustsFontSizeToFit
              accessibilityLabel={fill(t.matches.finalScore, {
                home: fixture.home.name,
                away: fixture.away.name,
                sh: fixture.score!.home,
                sa: fixture.score!.away,
              })}
            >
              {fixture.score!.home} – {fixture.score!.away}
            </Text>
          ) : score ? (
            <View
              className="items-center gap-1"
              accessible
              accessibilityLabel={fill(t.match.mostLikelyScoreLabel, {
                home: fixture.home.name,
                away: fixture.away.name,
                sh: score.home,
                sa: score.away,
                p: percent(score.probability, locale),
              })}
            >
              <Text className="text-center font-body text-xs text-muted">{t.match.mostLikelyScore}</Text>
              <Text
                className="font-display text-4xl text-foreground"
                numberOfLines={1}
                adjustsFontSizeToFit
                testID="most-likely-score"
              >
                {score.home} – {score.away}
              </Text>
              <Text className="text-center font-body text-xs text-faint">
                {fill(t.match.scoreChance, { p: percent(score.probability, locale) })}
              </Text>
            </View>
          ) : (
            <Text className="font-body text-lg text-subtle">{t.common.vs}</Text>
          )}
        </View>
        <TeamBlock team={fixture.away} form={fixture.away_detail.form} />
      </View>
      {prediction && !prediction.locked ? (
        <Text className="text-center font-body text-sm text-soft">
          {t.match.statusLine[prediction.status]}
          {prediction.confidence
            ? ` · ${fill(t.matches.confidenceLine, { level: t.matches.confidence[prediction.confidence] }).toLowerCase()}`
            : ""}
        </Text>
      ) : null}
    </View>
  );
}

const FORM_CLASS = { W: "bg-primary", D: "bg-draw", L: "bg-away" } as const;

function TeamBlock({ team, form }: { team: FixtureDetail["home"]; form: FixtureDetail["home_detail"]["form"] }) {
  const t = useMessages();
  const name = team.name;
  const last = form.slice(-5);
  return (
    <View className="flex-1 items-center gap-2">
      {/* logo ou initiales, décoratifs : le nom suit */}
      <TeamLogo team={team} size="lg" />
      <Text className="text-center font-display-semibold text-lg text-foreground">{name}</Text>
      {last.length ? (
        // 5 pastilles de 18 px et 4 espaces de 2 px (98 px) : une seule rangée dès 360 dp
        <View
          className="flex-row flex-wrap justify-center gap-0.5"
          accessible
          accessibilityLabel={fill(t.match.form, {
            team: name,
            list: last.map((f) => t.match.formWord[f.result]).join(", "),
          })}
        >
          {last.map((f) => (
            <View
              key={f.fixture_id}
              className={`min-h-[18px] min-w-[18px] items-center justify-center rounded-sm px-0.5 ${FORM_CLASS[f.result]}`}
            >
              <Text
                className={`font-body-bold text-xs ${f.result === "W" ? "text-on-primary" : "text-foreground"}`}
                maxFontSizeMultiplier={1.5}
              >
                {t.match.formLetter[f.result]}
              </Text>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
}

function Body({
  fixture,
  prediction,
  tab,
  setTab,
}: {
  fixture: FixtureDetail;
  prediction: Prediction;
  tab: Tab;
  setTab: (tab: Tab) => void;
}) {
  const t = useMessages();
  return (
    <View className="gap-4">
      {prediction.locked ? (
        <>
          <LockedCard />
          <Absences fixture={fixture} prediction={undefined} />
        </>
      ) : (
        <>
          <Segmented
            options={[
              { value: "probabilities", label: t.match.tabs.probabilities },
              { value: "why", label: t.match.tabs.why },
              { value: "absences", label: t.match.tabs.absences },
            ]}
            selected={tab}
            onSelect={setTab}
          />
          {tab === "probabilities" ? <Probabilities fixture={fixture} prediction={prediction} /> : null}
          {tab === "why" ? <Factors fixture={fixture} prediction={prediction} /> : null}
          {tab === "absences" ? <Absences fixture={fixture} prediction={prediction} /> : null}
          <Quality prediction={prediction} />
        </>
      )}
      <LedgerFooter prediction={prediction} />
    </View>
  );
}

function Card({ children, testID }: { children: React.ReactNode; testID?: string }) {
  return (
    <View testID={testID} className="gap-3 rounded-card border border-border bg-surface p-4">
      {children}
    </View>
  );
}

function Probabilities({ fixture, prediction }: { fixture: FixtureDetail; prediction: Prediction }) {
  const t = useMessages();
  const locale = useLocale();
  const p = prediction.probabilities;
  const rows = p
    ? [
        { label: fixture.home.name, value: p.home, bar: "bg-home" },
        { label: t.match.drawLong, value: p.draw, bar: "bg-draw" },
        { label: fixture.away.name, value: p.away, bar: "bg-away" },
      ]
    : [];
  const markets = [
    { label: t.match.over25, value: prediction.over_25 },
    { label: t.match.btts, value: prediction.btts },
    { label: fill(t.match.doubleChance, { home: fixture.home.name }), value: prediction.double_chance?.home_or_draw },
  ].filter((m): m is { label: string; value: number } => typeof m.value === "number");
  const xg = prediction.expected_goals;
  return (
    <View className="gap-4" testID="probabilities">
      {rows.length ? (
        <Card>
          <Text className="font-body-semibold text-base text-foreground">{t.match.result}</Text>
          {rows.map((r) => (
            <View key={r.label} className="gap-1.5" accessible accessibilityLabel={`${r.label} ${percent(r.value, locale)}`}>
              <View className="flex-row justify-between">
                <Text className="font-body text-md text-soft">{r.label}</Text>
                <Text className="font-display-semibold text-md text-foreground">{percent(r.value, locale)}</Text>
              </View>
              <View className="h-2 overflow-hidden rounded-bar bg-border">
                <View className={`h-2 rounded-bar ${r.bar} ${widthClass(r.value)}`} />
              </View>
            </View>
          ))}
        </Card>
      ) : null}
      <View className="flex-row flex-wrap gap-3">
        {markets.map((m) => (
          <Tile key={m.label} label={m.label} value={percent(m.value, locale)} />
        ))}
        {xg ? (
          <Tile
            label={t.match.expectedGoals}
            value={`${decimal(xg.home, locale)} – ${decimal(xg.away, locale)}`}
            spoken={fill(t.match.expectedGoalsSpoken, {
              home: fixture.home.name,
              h: decimal(xg.home, locale),
              away: fixture.away.name,
              a: decimal(xg.away, locale),
            })}
          />
        ) : null}
      </View>
    </View>
  );
}

function Tile({ label, value, spoken }: { label: string; value: string; spoken?: string }) {
  return (
    <View className="min-w-[46%] flex-1 gap-1 rounded-card border border-border bg-surface p-4" accessible accessibilityLabel={spoken ?? `${label} ${value}`}>
      <Text className="font-body text-sm text-muted">{label}</Text>
      <Text className="font-display text-2xl text-foreground">{value}</Text>
    </View>
  );
}

function PointsPill({ points }: { points: number }) {
  const locale = useLocale();
  const positive = Math.round(points * 10) / 10 >= 0;
  return (
    <Text
      className={`min-w-12 rounded-sm px-2 py-1 text-center font-display-semibold text-md ${
        positive ? "bg-positive-bg text-positive" : "bg-negative-bg text-negative"
      }`}
    >
      {signedPoints(points, locale)}
    </Text>
  );
}

function Factors({ fixture, prediction }: { fixture: FixtureDetail; prediction: Prediction }) {
  const t = useMessages();
  const locale = useLocale();
  const factors = [...(prediction.factors ?? [])].sort((a, b) => Math.abs(b.points) - Math.abs(a.points));
  return (
    <Card testID="factors">
      <Text className="font-body-semibold text-base text-foreground">{t.match.whyTitle}</Text>
      {factors.length === 0 ? <Text className="font-body text-md text-muted">{t.match.noFactors}</Text> : null}
      {factors.map((f) => (
        <View
          key={f.factor}
          className="flex-row items-start gap-3 border-t border-border pt-3"
          accessible
          accessibilityLabel={[f, ...(f.players ?? [])]
            .map(
              (item) =>
                `${locale === "fr" ? item.label_fr : item.label_en}, ${spokenPoints(item.points, locale, t.match)}`,
            )
            .join(". ")}
        >
          <PointsPill points={f.points} />
          <View className="flex-1 gap-1">
            <Text className="font-body-semibold text-md text-foreground">
              {locale === "fr" ? f.label_fr : f.label_en}
            </Text>
            {f.players?.map((p) => (
              <Text key={p.player_id} className="font-body text-sm text-muted">
                {locale === "fr" ? p.label_fr : p.label_en} · {fill(t.match.points, { v: signedPoints(p.points, locale) })}
              </Text>
            ))}
          </View>
        </View>
      ))}
      <Text className="font-body text-xs text-faint">{fill(t.match.whyFootnote, { home: fixture.home.name })}</Text>
    </Card>
  );
}

function Absences({ fixture, prediction }: { fixture: FixtureDetail; prediction: Prediction | undefined }) {
  const t = useMessages();
  const locale = useLocale();
  const impacts = playerImpacts(prediction);
  const sides = [
    { name: fixture.home.name, list: fixture.home_detail.absences },
    { name: fixture.away.name, list: fixture.away_detail.absences },
  ];
  return (
    <View className="gap-4" testID="absences">
      {sides.map((side) => (
        <Card key={side.name}>
          <View className="flex-row flex-wrap justify-between gap-x-3" accessible>
            <Text className="font-body-semibold text-base text-foreground">{side.name}</Text>
            <Text className="font-body text-sm text-muted">
              {side.list.length ? fill(t.match.absentCount, { n: side.list.length }) : t.match.noAbsence}
            </Text>
          </View>
          {side.list.map((a) => {
            const impact = impacts.get(a.player_id);
            const status = [
              a.type === "Questionable" ? t.match.absenceType.questionable : t.match.absenceType.missing,
              absenceReason(a, t),
              a.availability === "estimated" ? t.match.estimated : null,
            ].filter(Boolean);
            return (
              <View
                key={a.player_id}
                className="flex-row items-center gap-3 border-t border-border pt-3"
                accessible
                accessibilityLabel={[
                  a.player,
                  ...status,
                  impact !== undefined ? spokenPoints(impact, locale, t.match) : null,
                ]
                  .filter(Boolean)
                  .join(", ")}
              >
                <View className="flex-1 gap-0.5">
                  <Text className="font-body-semibold text-md text-foreground">{a.player}</Text>
                  <Text className="font-body text-sm text-muted">{status.join(" · ")}</Text>
                </View>
                {impact !== undefined ? (
                  <Text className="font-display-semibold text-md text-soft">
                    {fill(t.match.points, { v: signedPoints(impact, locale) })}
                  </Text>
                ) : null}
              </View>
            );
          })}
        </Card>
      ))}
      {prediction ? (
        <Text className="font-body text-xs text-faint">{fill(t.match.absencesFootnote, { home: fixture.home.name })}</Text>
      ) : null}
    </View>
  );
}

function Quality({ prediction }: { prediction: Prediction }) {
  const t = useMessages();
  if (!prediction.data_quality) return null;
  const notes = qualityNotes(prediction.data_quality, t.match.quality);
  return (
    <View testID="data-quality" className="gap-2 rounded-md border border-border px-4 py-3">
      <Text className="font-body-semibold text-md text-foreground">{t.match.qualityTitle}</Text>
      {notes.length ? (
        notes.map((n) => (
          // puce décorative : lue sans elle
          <Text key={n} className="font-body text-sm text-warning" accessibilityLabel={n}>
            · {n}
          </Text>
        ))
      ) : (
        <Text className="font-body text-sm text-muted">{t.match.qualityOk}</Text>
      )}
    </View>
  );
}

function LedgerFooter({ prediction }: { prediction: Prediction }) {
  const t = useMessages();
  const locale = useLocale();
  return (
    <View testID="ledger-footer" className="flex-row gap-3 rounded-md border border-dashed border-border-strong px-4 py-3">
      <LockIcon size={18} color={colors.muted} />
      <View className="flex-1 gap-1">
        <Text className="font-body text-xs text-muted">
          {fill(t.match.ledgerFooter, {
            date: shortDateTime(prediction.published_at, locale),
            hash: shortHash(prediction.ledger_hash),
          })}
        </Text>
        {prediction.replay ? <Text className="font-body text-xs text-warning">{t.match.replay}</Text> : null}
      </View>
    </View>
  );
}
