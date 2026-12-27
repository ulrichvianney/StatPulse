// Track record (maquette `TrackRecord`) : deux vues bien séparées, « En conditions réelles »
// (pronostics publiés avant match et réglés) et « Backtest du prototype » (saisons passées).
// Les chiffres sont affichés tels quels, y compris défavorables (DESIGN.md).
import * as WebBrowser from "expo-web-browser";
import { useState } from "react";
import { Pressable, Text, useWindowDimensions, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { Segmented, STACK_FONT_SCALE } from "@/components/chips";
import { LockIcon } from "@/components/icons";
import { widthClass } from "@/components/probability-bar";
import { Screen } from "@/components/screen";
import { EmptyState, ErrorState, SkeletonList } from "@/components/states";
import { ApiError } from "@/lib/api";
import { decimal, percent, shortHash } from "@/lib/format";
import { competitionName, dayDate } from "@/lib/matches";
import { fill } from "@/lib/messages";
import { useBacktest, useLedgerDays, useTrackRecord } from "@/lib/queries";
import { useLocale, useMessages } from "@/stores/locale";
import { useMetaStore } from "@/stores/meta";

type View_ = "live" | "backtest";
type LiveRecord = NonNullable<ReturnType<typeof useTrackRecord>["data"]>["data"];
type BacktestData = NonNullable<ReturnType<typeof useBacktest>["data"]>["data"];

export default function TrackRecordScreen() {
  const t = useMessages();
  const [view, setView] = useState<View_>("live");
  const live = useTrackRecord();
  const backtest = useBacktest();
  const days = useLedgerDays();
  const refresh = () => {
    live.refetch();
    backtest.refetch();
    days.refetch();
  };
  return (
    <Screen refreshing={live.isRefetching || backtest.isRefetching || days.isRefetching} onRefresh={refresh}>
      <View>
        <Text accessibilityRole="header" className="font-display text-3xl text-foreground">
          {t.trackRecord.title}
        </Text>
        {/* « enregistrés avant le coup d'envoi » : vrai pour la vue réelle seulement */}
        {view === "live" ? <Text className="mt-2 font-body text-base text-soft">{t.trackRecord.intro}</Text> : null}
      </View>
      <Segmented
        options={[
          { value: "live", label: t.trackRecord.views.live },
          { value: "backtest", label: t.trackRecord.views.backtest },
        ]}
        selected={view}
        onSelect={setView}
      />
      {view === "live" ? (
        live.isPending ? (
          <SkeletonList count={2} />
        ) : live.isError && !live.data ? (
          <ErrorState error={live.error} onRetry={() => live.refetch()} />
        ) : live.data ? (
          <Live record={live.data.data} />
        ) : null
      ) : backtest.isPending ? (
        <SkeletonList count={2} />
      ) : backtest.isError && !backtest.data ? (
        <ErrorState error={backtest.error} onRetry={() => backtest.refetch()} />
      ) : backtest.data ? (
        <Backtest data={backtest.data.data} onRetry={() => void backtest.refetch()} />
      ) : null}
      <SealedDays query={days} />
    </Screen>
  );
}

function Stat({ label, value, note, testID }: { label: string; value: string; note: string; testID?: string }) {
  return (
    <View testID={testID} className="flex-1 gap-1 rounded-card border border-border bg-surface p-4" accessible accessibilityLabel={`${label} ${value}, ${note}`}>
      <Text className="font-body text-sm text-muted">{label}</Text>
      <Text className="font-display text-3xl text-foreground">{value}</Text>
      <Text className="font-body text-xs text-faint">{note}</Text>
    </View>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <View className="gap-3 rounded-card border border-border bg-surface p-4">
      <Text accessibilityRole="header" className="font-body-semibold text-base text-foreground">
        {title}
      </Text>
      {children}
    </View>
  );
}

const LEFTS = Array.from({ length: 101 }, (_, i) => `left-[${i}%]`);
const leftClass = (p: number) => LEFTS[Math.max(0, Math.min(99, Math.round(p * 100)))];

type Bin = { range?: number[]; label?: string; mean_predicted: number; observed_rate: number; count?: number };

// sous ce nombre d'issues, une tranche de la calibration réelle est peu significative
export const MIN_BIN_COUNT = 30;

export function Calibration({ bins, gap }: { bins: Bin[]; gap?: number }) {
  const t = useMessages();
  const locale = useLocale();
  // texte agrandi : la tranche, le nombre d'issues et le taux passent au-dessus de la barre,
  // sinon les colonnes étroites coupent « issues » ou « 20 % » au milieu
  const stacked = useWindowDimensions().fontScale >= STACK_FONT_SCALE;
  return (
    <Card title={t.trackRecord.calibrationTitle}>
      <Text className="font-body text-sm text-muted">
        {t.trackRecord.calibrationIntro}
        {gap !== undefined ? ` ${fill(t.trackRecord.calibrationGap, { gap: decimal(gap, locale, 1) })}` : ""}
      </Text>
      {bins.map((b) => {
        const bin = b.label ?? (b.range ? `${Math.round(b.range[0] * 100)}-${percent(b.range[1], locale)}` : "");
        const count =
          b.count !== undefined
            ? fill(t.trackRecord.calibrationCount, { n: b.count.toLocaleString(locale === "fr" ? "fr-FR" : "en-GB") })
            : null;
        const low = b.count !== undefined && b.count < MIN_BIN_COUNT;
        const observed = percent(b.observed_rate, locale);
        const bar = (
          <View className={`h-2.5 justify-center rounded-bar bg-border ${stacked ? "" : "flex-1"}`}>
            <View className={`absolute bottom-0 left-0 top-0 rounded-bar bg-primary ${widthClass(b.observed_rate)}`} />
            <View className={`absolute -bottom-1 -top-1 w-0.5 bg-foreground ${leftClass(b.mean_predicted)}`} />
          </View>
        );
        return (
          <View
            key={bin}
            className={`${stacked ? "gap-2" : "flex-row items-center gap-3"} ${low ? "opacity-40" : ""}`}
            accessible
            accessibilityLabel={`${fill(t.trackRecord.calibrationRow, {
              bin,
              predicted: percent(b.mean_predicted, locale),
              observed,
            })}${count ? ` · ${count}` : ""}`}
            testID={low ? "calibration-low" : undefined}
          >
            {stacked ? (
              <>
                <View className="flex-row flex-wrap items-baseline justify-between gap-x-3" testID="calibration-stacked">
                  <View className="flex-row flex-wrap items-baseline gap-x-2">
                    <Text className="font-body text-sm text-muted">{bin}</Text>
                    {count ? <Text className="font-body text-xs text-faint">{count}</Text> : null}
                  </View>
                  <Text className="font-body-bold text-sm text-foreground">{observed}</Text>
                </View>
                {bar}
              </>
            ) : (
              <>
                <View className="w-16">
                  <Text className="font-body text-sm text-muted">{bin}</Text>
                  {count ? <Text className="font-body text-xs text-faint">{count}</Text> : null}
                </View>
                {bar}
                <Text className="min-w-11 text-right font-body-bold text-sm text-foreground">{observed}</Text>
              </>
            )}
          </View>
        );
      })}
      <Text className="font-body text-xs text-faint">{t.trackRecord.calibrationLegend}</Text>
      {bins.some((b) => b.count !== undefined && b.count < MIN_BIN_COUNT) ? (
        <Text className="font-body text-xs text-faint">{fill(t.trackRecord.calibrationLowVolume, { min: MIN_BIN_COUNT })}</Text>
      ) : null}
    </Card>
  );
}

function Live({ record }: { record: LiveRecord }) {
  const t = useMessages();
  const locale = useLocale();
  if (record.settled === 0) return <EmptyState message={t.trackRecord.live.empty} />;
  return (
    <View className="gap-4" testID="track-live">
      {!record.enough_data ? (
        <Text accessibilityRole="alert" className="rounded-md border border-warning px-3 py-2 font-body text-md text-warning">
          {fill(t.trackRecord.live.notEnough, { settled: record.settled, min: record.min_settled })}
        </Text>
      ) : null}
      <View className="flex-row gap-3">
        {record.favourite_win_rate != null ? (
          <Stat
            label={t.trackRecord.favourite}
            value={percent(record.favourite_win_rate, locale)}
            note={fill(t.trackRecord.live.settled, { n: record.settled })}
          />
        ) : null}
        {record.log_loss != null ? (
          <Stat label={t.trackRecord.logLoss} value={decimal(record.log_loss, locale, 3)} note={t.trackRecord.logLossNote} />
        ) : null}
      </View>
      {record.calibration.length ? <Calibration bins={record.calibration} /> : null}
      {record.by_competition.length ? (
        <Card title={t.trackRecord.byCompetition}>
          {record.by_competition.map((c) => (
            <View key={c.competition_id} className="flex-row justify-between border-t border-border pt-2">
              <Text className="font-body text-md text-soft">
                {competitionName(c.competition ?? String(c.competition_id), locale)} · {c.settled}
              </Text>
              <Text className="font-body-bold text-md text-foreground">
                {c.favourite_win_rate != null ? percent(c.favourite_win_rate, locale) : "–"}
              </Text>
            </View>
          ))}
        </Card>
      ) : null}
      {record.replays_excluded > 0 ? (
        <Text className="font-body text-xs text-faint">{fill(t.trackRecord.live.replays, { n: record.replays_excluded })}</Text>
      ) : null}
    </View>
  );
}

// clés de la log loss dans le fichier de référence (libellés, pas des chiffres)
const MODEL_LOSS = "Combiné B + Elo recalibré";
const MARKET_LOSS = "Marché (clôture)";

function Backtest({ data, onRetry }: { data: BacktestData; onRetry: () => void }) {
  const t = useMessages();
  const locale = useLocale();
  // réponse d'un ancien format (cache d'avant une mise à jour) : jamais de plantage
  if (!data?.period?.seasons?.length || !data.all_matches?.calibration_bins) {
    return <ErrorState error={new ApiError(500, "format")} onRetry={onRetry} />;
  }
  const tag = locale === "fr" ? "fr-FR" : "en-GB";
  const all = data.all_matches;
  const league = data.league_matches_with_odds;
  const seasons = data.period.seasons;
  const period = `${seasons[0]} ${locale === "fr" ? "à" : "to"} ${seasons[seasons.length - 1]}`;
  // libellés du fichier en français (« 20-30 % ») : l'anglais colle le symbole
  const bins = all.calibration_bins.map((b) => ({
    label: b.bin.replace(" %", locale === "fr" ? "\u202f%" : "%"),
    mean_predicted: b.predicted,
    observed_rate: b.observed,
    count: b.n,
  }));
  const modelLoss = league.log_loss[MODEL_LOSS];
  const marketLoss = league.log_loss[MARKET_LOSS];
  return (
    <View className="gap-4" testID="track-backtest">
      <View className="flex-row items-center gap-2">
        <Text className="rounded-sm border border-border-strong px-2 py-0.5 font-body-semibold text-xs text-soft">
          {t.trackRecord.backtest.badge}
        </Text>
        <Text className="flex-1 font-body text-md text-muted">
          {fill(t.trackRecord.backtest.subtitle, { period, n: all.matches.toLocaleString(tag) })}
        </Text>
      </View>
      <View className="flex-row gap-3">
        <Stat testID="bt-favourite" label={t.trackRecord.favourite} value={percent(all.favourite_hit_rate, locale)} note={t.trackRecord.favouriteNote} />
        <Stat
          label={fill(t.trackRecord.highConfidence, { p: percent(all.high_confidence.threshold, locale) })}
          value={percent(all.high_confidence.hit_rate, locale)}
          note={fill(t.trackRecord.highConfidenceNote, { n: all.high_confidence.matches.toLocaleString(tag) })}
        />
      </View>
      <Stat testID="bt-log-loss" label={t.trackRecord.logLoss} value={decimal(all.log_loss, locale, 4)} note={t.trackRecord.logLossNote} />
      <Calibration bins={bins} gap={all.calibration_mean_abs_error_points} />
      <Card title={t.trackRecord.byCompetition}>
        {data.by_competition.map((c) => (
          <View key={c.competition} className="flex-row justify-between border-t border-border pt-2">
            <Text className="font-body text-md text-soft">
              {fill(t.trackRecord.byCompetitionRow, { name: competitionName(c.competition, locale), n: c.matches.toLocaleString(tag) })}
            </Text>
            <Text className="font-body-bold text-md text-foreground">{percent(c.favourite_hit_rate, locale)}</Text>
          </View>
        ))}
      </Card>
      {modelLoss !== undefined && marketLoss !== undefined ? (
        <View className="gap-2 rounded-card border border-border p-4" testID="market">
          <Text className="font-body-semibold text-base text-foreground">{t.trackRecord.market.title}</Text>
          <Text className="font-body text-sm text-muted">
            {fill(t.trackRecord.market.body, {
              n: league.matches.toLocaleString(tag),
              marketLoss: decimal(marketLoss, locale, 4),
              modelLoss: decimal(modelLoss, locale, 4),
              market: percent(league.favourite_hit_rate.market_close, locale),
              model: percent(league.favourite_hit_rate.model_C, locale),
            })}
          </Text>
          <Text className="font-body text-xs text-faint">{t.trackRecord.market.cups}</Text>
        </View>
      ) : null}
      <Text className="font-body text-xs text-faint">{t.trackRecord.backtest.note}</Text>
    </View>
  );
}

function SealedDays({ query }: { query: ReturnType<typeof useLedgerDays> }) {
  const t = useMessages();
  const locale = useLocale();
  const data = query.data?.data;
  const demo = useMetaStore((s) => s.mode === "demo");
  const fmt = new Intl.DateTimeFormat(locale === "fr" ? "fr-FR" : "en-GB", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" });
  return (
    <View className="gap-3 rounded-card border border-dashed border-border-strong p-4" testID="sealed-days">
      <View className="flex-row items-center gap-2">
        <LockIcon size={18} color={colors.muted} />
        <Text accessibilityRole="header" className="font-body-semibold text-base text-foreground">
          {t.trackRecord.sealed.title}
        </Text>
      </View>
      <Text className="font-body text-sm text-muted">{t.trackRecord.sealed.intro}</Text>
      {!data ? null : data.days.length === 0 ? (
        <Text className="font-body text-sm text-faint">{t.trackRecord.sealed.empty}</Text>
      ) : (
        data.days.map((d) => (
          <View key={d.day} className="gap-1 border-t border-border pt-2">
            <Text className="font-body text-sm text-soft">
              {fill(t.trackRecord.sealed.day, { day: fmt.format(dayDate(d.day)), n: d.entries, hash: d.last_hash ? shortHash(d.last_hash) : "–" })}
            </Text>
            {d.published ? (
              <Pressable accessibilityRole="link" onPress={() => WebBrowser.openBrowserAsync(d.published!.url)} className="min-h-11 justify-center">
                <Text className="font-body-semibold text-sm text-primary">{t.trackRecord.sealed.open}</Text>
              </Pressable>
            ) : data.repository ? (
              <Text className="font-body text-xs text-faint">{t.trackRecord.sealed.notPublished}</Text>
            ) : null}
          </View>
        ))
      )}
      {demo ? <Text className="font-body text-xs text-faint">{t.trackRecord.sealed.demo}</Text> : null}
    </View>
  );
}
