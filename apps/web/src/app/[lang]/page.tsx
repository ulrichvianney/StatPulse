import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Card, ProbabilityBar } from "@/components/ui";
import { percent } from "@/lib/format";
import { hasLocale, messages } from "@/lib/messages";
import { alternates } from "@/lib/site";

export async function generateMetadata({ params }: PageProps<"/[lang]">): Promise<Metadata> {
  const { lang } = await params;
  return { alternates: alternates(lang, "/") };
}

// Aperçu illustratif : équipes et chiffres fictifs, clairement présentés comme un exemple
const PREVIEW = { home: 0.46, draw: 0.27, away: 0.27 };

export default async function HomePage({ params }: PageProps<"/[lang]">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang];
  const h = t.home;
  return (
    <>
      <section className="grid gap-5">
        <h1 className="max-w-3xl font-display text-4xl font-bold text-foreground md:text-5xl">{h.title}</h1>
        <p className="max-w-3xl text-lg text-soft">{h.lead}</p>
        <div className="flex flex-wrap gap-3">
          <Link href={`/${lang}/track-record`} className="rounded-pill bg-primary px-6 py-3 font-body-semibold text-on-primary hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary">
            {h.trackCta}
          </Link>
          <Link href={`/${lang}/verify`} className="rounded-pill border border-border-strong px-6 py-3 font-body-semibold text-foreground hover:bg-surface focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary">
            {h.verifyCta}
          </Link>
        </div>
      </section>

      <section className="grid gap-4" aria-labelledby="what">
        <h2 id="what" className="font-display text-2xl font-bold">{h.whatTitle}</h2>
        <div className="grid gap-4 md:grid-cols-3">
          {h.what.map((item) => (
            <Card key={item.title}>
              <h3 className="font-body-semibold text-lg text-foreground">{item.title}</h3>
              <p className="text-base text-muted">{item.body}</p>
            </Card>
          ))}
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <Card title={h.notTitle}>
          <ul className="grid content-start gap-2">
            {h.not.map((line) => (
              <li key={line} className="flex gap-2 text-base text-soft">
                <span aria-hidden className="text-negative">✕</span>
                {line}
              </li>
            ))}
          </ul>
        </Card>
        <Card title={h.previewTitle}>
          <figure className="grid gap-3 rounded-card border border-border bg-background p-4" aria-describedby="preview-note">
            <p className="text-sm text-muted">{h.previewCompetition}</p>
            <div className="flex items-center justify-between font-display text-lg font-semibold">
              <span>{h.previewHome}</span>
              <span className="text-sm text-subtle">{t.competitions.vs}</span>
              <span>{h.previewAway}</span>
            </div>
            <ProbabilityBar
              home={PREVIEW.home}
              draw={PREVIEW.draw}
              away={PREVIEW.away}
              label={`${t.outcomes.home} ${percent(PREVIEW.home, lang)}, ${t.outcomes.draw} ${percent(PREVIEW.draw, lang)}, ${t.outcomes.away} ${percent(PREVIEW.away, lang)}`}
            />
            <div className="flex justify-between text-sm text-soft">
              <span>{percent(PREVIEW.home, lang)}</span>
              <span>{percent(PREVIEW.draw, lang)}</span>
              <span>{percent(PREVIEW.away, lang)}</span>
            </div>
            <ul className="grid gap-1 text-sm">
              <li className="rounded-sm bg-positive-bg px-2 py-1 text-positive">{h.previewFactors[0]}</li>
              <li className="rounded-sm bg-negative-bg px-2 py-1 text-negative">{h.previewFactors[1]}</li>
            </ul>
          </figure>
          <p id="preview-note" className="text-sm text-faint">{h.previewNote}</p>
        </Card>
      </section>

      <Card title={h.storesTitle}>
        <div className="flex flex-wrap gap-3">
          <span className="rounded-pill border border-border px-5 py-2 text-base text-muted">{h.appStore}</span>
          <span className="rounded-pill border border-border px-5 py-2 text-base text-muted">{h.googlePlay}</span>
        </div>
        <p className="text-sm text-faint">{h.storesNote}</p>
      </Card>
    </>
  );
}
