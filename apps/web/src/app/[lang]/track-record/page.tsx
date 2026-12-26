import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { Calibration } from "@/components/calibration";
import { Card, Loading, Notice, PageTitle, Stat, Unavailable } from "@/components/ui";
import { getBacktest, getTrackRecord } from "@/lib/api";
import { backtestPeriod, MARKET_LOSS, MODEL_LOSS } from "@/lib/backtest";
import { competitionByBacktestName } from "@/lib/competitions";
import { binLabel, decimal, integer, percent } from "@/lib/format";
import { fill, hasLocale, messages, type Locale } from "@/lib/messages";
import { alternates } from "@/lib/site";

export async function generateMetadata({ params }: PageProps<"/[lang]/track-record">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  return { title: messages[lang].track.title, description: messages[lang].track.lead, alternates: alternates(lang, "/track-record") };
}

export default async function TrackRecordPage({ params }: PageProps<"/[lang]/track-record">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang];
  return (
    <>
      <PageTitle title={t.track.title} lead={t.track.lead} />
      <section className="grid gap-4" aria-labelledby="live" data-testid="track-live">
        <h2 id="live" className="font-display text-2xl font-bold">{t.track.liveTitle}</h2>
        <p className="text-base text-muted">
          {t.track.liveLead}{" "}
          <Link href={`/${lang}/verify`} className="text-primary underline underline-offset-4">
            {t.track.sealedLink}
          </Link>
        </p>
        <Suspense fallback={<Loading text={t.common.loading} />}>
          <Live locale={lang} />
        </Suspense>
      </section>
      <section className="grid gap-4 rounded-card border border-dashed border-border-strong p-5" aria-labelledby="backtest" data-testid="track-backtest">
        <div className="flex flex-wrap items-center gap-3">
          <span className="rounded-sm border border-border-strong px-2 py-0.5 font-body-semibold text-sm text-soft">{t.track.backtestBadge}</span>
          <h2 id="backtest" className="font-display text-2xl font-bold">{t.track.backtestTitle}</h2>
        </div>
        <Suspense fallback={<Loading text={t.common.loading} />}>
          <Backtest locale={lang} />
        </Suspense>
      </section>
    </>
  );
}

async function Live({ locale }: { locale: Locale }) {
  const t = messages[locale];
  const res = await getTrackRecord();
  if (!res) return <Unavailable text={t.common.unavailable} />;
  const r = res.data;
  if (r.settled === 0) return <Unavailable text={t.track.empty} />;
  return (
    <div className="grid gap-4">
      {!r.enough_data ? <Notice>{fill(t.track.notEnough, { settled: r.settled, min: r.min_settled })}</Notice> : null}
      <div className="grid gap-3 sm:grid-cols-2">
        {r.favourite_win_rate != null ? (
          <Stat label={t.track.favourite} value={percent(r.favourite_win_rate, locale)} note={fill(t.track.settled, { n: integer(r.settled, locale) })} />
        ) : null}
        {r.log_loss != null ? <Stat label={t.track.logLoss} value={decimal(r.log_loss, locale, 3)} note={t.track.logLossNote} /> : null}
      </div>
      {r.calibration.length ? (
        <Calibration
          locale={locale}
          rows={r.calibration.map((b) => ({
            label: `${Math.round(b.range[0] * 100)}-${percent(b.range[1], locale)}`,
            predicted: b.mean_predicted,
            observed: b.observed_rate,
            count: b.count,
          }))}
        />
      ) : null}
      {r.by_competition.length ? (
        <Card title={t.track.byCompetition}>
          <ul className="grid gap-2">
            {r.by_competition.map((c) => (
              <li key={c.competition_id} className="flex justify-between border-t border-border pt-2 text-base">
                <span className="text-soft">
                  {c.competition ?? c.competition_id} · {fill(t.track.settled, { n: integer(c.settled, locale) })}
                </span>
                <span className="font-body-semibold">{c.favourite_win_rate != null ? percent(c.favourite_win_rate, locale) : "–"}</span>
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
      {r.replays_excluded > 0 ? <p className="text-sm text-faint">{fill(t.track.replays, { n: r.replays_excluded })}</p> : null}
    </div>
  );
}

async function Backtest({ locale }: { locale: Locale }) {
  const t = messages[locale];
  const res = await getBacktest();
  if (!res) return <Unavailable text={t.common.unavailable} />;
  const b = res.data;
  const all = b.all_matches;
  const league = b.league_matches_with_odds;
  const modelLoss = league.log_loss[MODEL_LOSS];
  const marketLoss = league.log_loss[MARKET_LOSS];
  return (
    <div className="grid gap-4">
      <p className="text-base text-muted">
        {fill(t.track.backtestLead, { period: backtestPeriod(b, locale), n: integer(all.matches, locale) })}
      </p>
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat testId="bt-favourite" label={t.track.favourite} value={percent(all.favourite_hit_rate, locale)} note={t.track.favouriteNote} />
        <Stat
          label={fill(t.track.highConfidence, { p: percent(all.high_confidence.threshold, locale) })}
          value={percent(all.high_confidence.hit_rate, locale)}
          note={fill(t.track.highConfidenceNote, { n: integer(all.high_confidence.matches, locale) })}
        />
        <Stat testId="bt-log-loss" label={t.track.logLoss} value={decimal(all.log_loss, locale, 4)} note={t.track.logLossNote} />
      </div>
      <Calibration
        locale={locale}
        gap={decimal(all.calibration_mean_abs_error_points, locale, 1)}
        rows={all.calibration_bins.map((bin) => ({
          label: binLabel(bin.bin, locale),
          predicted: bin.predicted,
          observed: bin.observed,
          count: bin.n,
        }))}
      />
      <Card title={t.track.byCompetition}>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] border-collapse text-left text-base">
            <thead>
              <tr className="text-sm text-muted">
                {t.track.competitionHead.map((h) => (
                  <th key={h} scope="col" className="border-b border-border py-2 pr-3 font-body-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {b.by_competition.map((c) => {
                const info = competitionByBacktestName(c.competition);
                return (
                  <tr key={c.competition}>
                    <th scope="row" className="border-b border-border py-2 pr-3 font-body-medium text-soft">
                      {info ? (
                        <Link href={`/${locale}/competitions/${info.slug}`} className="hover:text-foreground hover:underline">
                          {info.name[locale]}
                        </Link>
                      ) : (
                        c.competition
                      )}
                    </th>
                    <td className="border-b border-border py-2 pr-3">{integer(c.matches, locale)}</td>
                    <td className="border-b border-border py-2 pr-3">{percent(c.favourite_hit_rate, locale)}</td>
                    <td className="border-b border-border py-2 pr-3">{decimal(c.log_loss, locale, 4)}</td>
                    <td className="border-b border-border py-2 text-muted">
                      {c.market_close_log_loss != null ? decimal(c.market_close_log_loss, locale, 4) : "–"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
      {modelLoss !== undefined && marketLoss !== undefined ? (
        <Card title={t.track.marketTitle}>
          <p className="text-base text-soft" data-testid="market">
            {fill(t.track.marketBody, {
              n: integer(league.matches, locale),
              marketLoss: decimal(marketLoss, locale, 4),
              modelLoss: decimal(modelLoss, locale, 4),
              market: percent(league.favourite_hit_rate.market_close, locale),
              model: percent(league.favourite_hit_rate.model_C, locale),
            })}
          </p>
          <p className="text-sm text-faint">{t.track.marketCups}</p>
        </Card>
      ) : null}
      {/* notes du fichier de référence reformulées dans messages.ts (FR/EN, sans chiffre du
          backtest écrit en dur ni mot interdit) */}
      <details className="rounded-card border border-border p-4 text-sm text-muted">
        <summary className="cursor-pointer font-body-semibold text-soft">{t.track.notesTitle}</summary>
        <ul className="mt-2 grid list-disc gap-1 pl-5">
          {[t.track.methodNote, ...t.track.notes].map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      </details>
    </div>
  );
}

