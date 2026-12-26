import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { LocalTime } from "@/components/local-time";
import { Card, Loading, PageTitle, ProbabilityBar, Unavailable } from "@/components/ui";
import { getBacktest, getCompetitions, getFixtures, getTrackRecord, type Schemas } from "@/lib/api";
import { COMPETITIONS, competitionBySlug, type CompetitionInfo } from "@/lib/competitions";
import { decimal, integer, percent } from "@/lib/format";
import { fill, hasLocale, locales, messages, type Locale } from "@/lib/messages";
import { alternates } from "@/lib/site";

const DAYS_AHEAD = 7;
/** Matchs encore à jouer (reportés, annulés, suspendus, arrêtés ou attribués exclus). */
const UPCOMING = new Set(["NS", "TBD"]);

export function generateStaticParams() {
  return locales.flatMap((lang) => COMPETITIONS.map((c) => ({ lang, slug: c.slug })));
}

export async function generateMetadata({ params }: PageProps<"/[lang]/competitions/[slug]">): Promise<Metadata> {
  const { lang, slug } = await params;
  const info = competitionBySlug(slug);
  if (!hasLocale(lang) || !info) return {};
  return {
    title: info.name[lang],
    description: `${info.name[lang]} — ${messages[lang].competitions.upcomingNote}`,
    alternates: alternates(lang, `/competitions/${slug}`),
  };
}

export default async function CompetitionPage({ params }: PageProps<"/[lang]/competitions/[slug]">) {
  const { lang, slug } = await params;
  const info = competitionBySlug(slug);
  if (!hasLocale(lang) || !info) notFound();
  const t = messages[lang];
  return (
    <>
      <PageTitle title={info.name[lang]} />
      <section className="grid gap-4" aria-labelledby="upcoming">
        <h2 id="upcoming" className="font-display text-2xl font-bold">{t.competitions.upcoming}</h2>
        <p className="text-base text-muted">{t.competitions.upcomingNote}</p>
        <Suspense fallback={<Loading text={t.common.loading} />}>
          <Upcoming info={info} locale={lang} />
        </Suspense>
      </section>
      <Card title={t.competitions.methodTitle}>
        <p className="text-base text-soft">{t.competitions.methodBody}</p>
        <Link href={`/${lang}/methodology`} className="text-base text-primary underline-offset-4 hover:underline">
          {t.competitions.methodLink}
        </Link>
      </Card>
      <Card title={t.competitions.trackTitle}>
        <Suspense fallback={<Loading text={t.common.loading} />}>
          <CompetitionRecord info={info} locale={lang} />
        </Suspense>
      </Card>
    </>
  );
}

/** Jours AAAA-MM-JJ (UTC) à partir de l'heure de l'API (simulée en démo). */
function nextDays(nowIso: string, count: number): string[] {
  const start = new Date(nowIso);
  return Array.from({ length: count }, (_, i) =>
    new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate() + i)).toISOString().slice(0, 10),
  );
}

async function resolveId(info: CompetitionInfo): Promise<{ id: number; now: string } | null> {
  const res = await getCompetitions();
  const found = res?.data.find((c) => c.api_sports_id === info.apiSportsId);
  return res && found ? { id: found.id, now: res.meta.now } : null;
}

async function Upcoming({ info, locale }: { info: CompetitionInfo; locale: Locale }) {
  const t = messages[locale];
  const resolved = await resolveId(info);
  if (!resolved) return <Unavailable text={t.common.unavailable} />;
  const pages = await Promise.all(nextDays(resolved.now, DAYS_AHEAD).map((day) => getFixtures(day)));
  if (pages.some((p) => p === null)) return <Unavailable text={t.common.unavailable} />;
  const now = new Date(resolved.now).getTime();
  const fixtures = pages
    .flatMap((p) => p?.data ?? [])
    .filter(
      (f) =>
        f.competition.id === resolved.id && UPCOMING.has(f.status) && new Date(f.kickoff_at).getTime() > now,
    );
  if (!fixtures.length) return <Unavailable text={t.competitions.upcomingEmpty} />;
  return (
    <ul className="grid gap-3" data-testid="upcoming">
      {fixtures.map((f) => (
        <li key={f.id}>
          <FixtureRow fixture={f} locale={locale} />
        </li>
      ))}
    </ul>
  );
}

function FixtureRow({ fixture: f, locale }: { fixture: Schemas["FixtureSummary"]; locale: Locale }) {
  const t = messages[locale];
  const p = f.prediction;
  const probs = p && !p.locked ? p.probabilities : null;
  return (
    <article className="grid gap-3 rounded-card border border-border bg-surface p-4" data-testid={probs ? "fixture-free" : "fixture-locked"}>
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-muted">
        <LocalTime iso={f.kickoff_at} locale={locale} />
        {probs ? (
          <span className="rounded-sm bg-primary-soft px-2 py-0.5 font-body-semibold text-primary">{t.competitions.free}</span>
        ) : p ? (
          <span className="rounded-sm border border-border-strong px-2 py-0.5 font-body-semibold text-soft">{t.competitions.vip}</span>
        ) : (
          <span className="text-faint">{t.competitions.pending}</span>
        )}
      </div>
      <h3 className="flex flex-wrap items-center justify-between gap-2 font-display text-lg font-semibold">
        <span>{f.home.name}</span>
        <span className="text-sm font-normal text-subtle">{t.competitions.vs}</span>
        <span>{f.away.name}</span>
      </h3>
      {probs ? (
        <>
          <ProbabilityBar
            home={probs.home}
            draw={probs.draw}
            away={probs.away}
            label={`${f.home.name} ${percent(probs.home, locale)}, ${t.outcomes.draw} ${percent(probs.draw, locale)}, ${f.away.name} ${percent(probs.away, locale)}`}
          />
          <div className="flex justify-between text-base">
            <span>
              {percent(probs.home, locale)} <span className="text-sm text-muted">{t.outcomes.home}</span>
            </span>
            <span>
              {percent(probs.draw, locale)} <span className="text-sm text-muted">{t.outcomes.draw}</span>
            </span>
            <span>
              {percent(probs.away, locale)} <span className="text-sm text-muted">{t.outcomes.away}</span>
            </span>
          </div>
          {p?.confidence ? <p className="text-sm text-soft">{t.confidence[p.confidence]}</p> : null}
        </>
      ) : null}
    </article>
  );
}

async function CompetitionRecord({ info, locale }: { info: CompetitionInfo; locale: Locale }) {
  const t = messages[locale].competitions;
  const [resolved, live, backtest] = await Promise.all([resolveId(info), getTrackRecord(), getBacktest()]);
  if (!live && !backtest) return <Unavailable text={messages[locale].common.unavailable} />;
  const own = live?.data.by_competition.find((c) => c.competition_id === resolved?.id);
  const bt = backtest?.data.by_competition.find((c) => c.competition === info.backtestName);
  return (
    <ul className="grid gap-2 text-base text-soft">
      <li>
        {own && own.settled > 0 && own.favourite_win_rate != null
          ? fill(t.liveLine, { n: integer(own.settled, locale), rate: percent(own.favourite_win_rate, locale) })
          : t.liveNone}
      </li>
      {bt ? (
        <>
          <li>
            {fill(t.backtestLine, {
              n: integer(bt.matches, locale),
              rate: percent(bt.favourite_hit_rate, locale),
              loss: decimal(bt.log_loss, locale, 4),
            })}
          </li>
          <li className="text-muted">
            {bt.market_close_log_loss != null ? fill(t.marketLine, { loss: decimal(bt.market_close_log_loss, locale, 4) }) : t.noMarket}
          </li>
        </>
      ) : null}
    </ul>
  );
}
