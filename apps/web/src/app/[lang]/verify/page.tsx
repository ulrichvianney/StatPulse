import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { Card, Loading, Notice, PageTitle, Unavailable } from "@/components/ui";
import { getLedgerDays } from "@/lib/api";
import { integer } from "@/lib/format";
import { fill, hasLocale, messages, type Locale } from "@/lib/messages";
import { alternates, publicApiBase } from "@/lib/site";

const SCRIPT = "/downloads/verify_ledger.py";

export async function generateMetadata({ params }: PageProps<"/[lang]/verify">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  return { title: messages[lang].verify.title, description: messages[lang].verify.lead, alternates: alternates(lang, "/verify") };
}

export default async function VerifyPage({ params }: PageProps<"/[lang]/verify">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang].verify;
  return (
    <>
      <PageTitle title={t.title} lead={t.lead} />
      <Card title={t.principleTitle}>
        <p className="text-base text-soft">{t.principle}</p>
      </Card>
      <section className="grid gap-4" aria-labelledby="sealed" data-testid="sealed-days">
        <h2 id="sealed" className="font-display text-2xl font-bold">{t.daysTitle}</h2>
        <Suspense fallback={<Loading text={messages[lang].common.loading} />}>
          <SealedDays locale={lang} />
        </Suspense>
      </section>
      <Card title={t.howTitle}>
        <ol className="grid list-decimal gap-2 pl-5 text-base text-soft">
          {t.steps.map((s) => (
            <li key={s}>{s}</li>
          ))}
        </ol>
        <a
          href={SCRIPT}
          download
          data-testid="download-script"
          className="justify-self-start rounded-pill bg-primary px-5 py-2.5 font-body-semibold text-on-primary hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        >
          {t.download}
        </a>
        <div className="grid gap-2">
          <p className="text-sm text-muted">{t.commandLabel}</p>
          <Suspense fallback={<Loading text={messages[lang].common.loading} />}>
            <Commands locale={lang} />
          </Suspense>
        </div>
      </Card>
    </>
  );
}

/** Commandes avec l'adresse publique de l'API, lue à la requête (pas figée au build). */
async function Commands({ locale }: { locale: Locale }) {
  await connection();
  const api = publicApiBase();
  const [day, file] = locale === "en" ? ["YYYY-MM-DD", "<'Published file' link>"] : ["AAAA-MM-JJ", "<lien « Fichier publié »>"];
  return (
    <pre className="overflow-x-auto rounded-sm border border-border bg-background p-3 font-mono text-sm text-soft">
      {[
        `python verify_ledger.py --api ${api}`,
        `python verify_ledger.py --api ${api} --days 30`,
        `python verify_ledger.py --api ${api} --day ${day} --published ${file}`,
        `python verify_ledger.py --file ${locale === "en" ? "saved-day.json" : "jour-enregistre.json"}`,
      ].join("\n")}
    </pre>
  );
}

async function SealedDays({ locale }: { locale: Locale }) {
  const t = messages[locale].verify;
  const res = await getLedgerDays(30);
  if (!res) return <Unavailable text={messages[locale].common.unavailable} />;
  const { days, repository } = res.data;
  const demo = res.meta.mode === "demo";
  return (
    <div className="grid gap-3">
      {demo ? <Notice tone="info">{t.demoChain}</Notice> : null}
      {repository ? (
        <p className="text-base">
          <a href={repository} className="text-primary underline-offset-4 hover:underline" rel="noopener">
            {t.repository}
          </a>
        </p>
      ) : null}
      {days.length === 0 ? (
        <Unavailable text={t.noDays} />
      ) : (
        <div className="overflow-x-auto rounded-card border border-border bg-surface p-4">
          <table className="w-full min-w-[640px] border-collapse text-left text-base">
            <thead>
              <tr className="text-sm text-muted">
                {t.daysHead.map((h) => (
                  <th key={h} scope="col" className="border-b border-border py-2 pr-3 font-body-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {days.map((d) => (
                <tr key={d.day} data-testid="sealed-day">
                  <th scope="row" className="border-b border-border py-2 pr-3 font-body-medium text-soft">
                    <time dateTime={d.day}>{d.day}</time>
                  </th>
                  <td className="border-b border-border py-2 pr-3">
                    {integer(d.entries, locale)}{" "}
                    <a href={`${publicApiBase()}/ledger/days/${d.day}/entries`} aria-label={fill(t.entriesLabel, { day: d.day })} className="text-sm text-primary underline-offset-4 hover:underline">
                      {t.entries}
                    </a>
                  </td>
                  <td className="border-b border-border py-2 pr-3 font-mono text-sm break-all text-soft">{d.last_hash}</td>
                  <td className="border-b border-border py-2 text-sm">
                    {d.published ? (
                      <a href={d.published.url} className="text-primary underline-offset-4 hover:underline" rel="noopener">
                        {t.published}
                      </a>
                    ) : demo ? (
                      <span className="text-faint">–</span>
                    ) : (
                      <span className="text-muted">{t.pending}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
