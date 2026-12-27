import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { RequestLinkForm } from "@/components/email-link";
import { Loading, Notice, PageTitle } from "@/components/ui";
import { hasLocale, messages, type Locale } from "@/lib/messages";
import { alternates, publicApiBase } from "@/lib/site";

// Page exigée par Google Play : supprimer son compte sans installer l'app (lien par e-mail,
// docs/adr/0014-e-mails-transactionnels.md).
export async function generateMetadata({ params }: PageProps<"/[lang]/account-deletion">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  const t = messages[lang].deletion;
  return { title: t.title, description: t.lead, alternates: alternates(lang, "/account-deletion") };
}

export default async function AccountDeletionPage({ params }: PageProps<"/[lang]/account-deletion">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang];
  const [fromApp, ...rest] = t.deletion.sections;
  return (
    <article className="grid max-w-3xl gap-8">
      <PageTitle title={t.deletion.title} lead={t.deletion.lead} />
      <Notice tone="info">{t.legal.draft}</Notice>
      {fromApp ? <Section title={fromApp.title} body={fromApp.body} /> : null}
      <section className="grid gap-3" aria-labelledby="web-deletion">
        <h2 id="web-deletion" className="font-display text-2xl font-bold">
          {t.deletion.webTitle}
        </h2>
        {t.deletion.webBody.map((p) => (
          <p key={p} className="text-lg leading-relaxed text-soft">
            {p}
          </p>
        ))}
        <Suspense fallback={<Loading text={t.common.loading} />}>
          <Form locale={lang} />
        </Suspense>
      </section>
      {rest.map((s) => (
        <Section key={s.title} title={s.title} body={s.body} />
      ))}
    </article>
  );
}

function Section({ title, body }: { title: string; body: readonly string[] }) {
  return (
    <section className="grid gap-3">
      <h2 className="font-display text-2xl font-bold">{title}</h2>
      {body.map((p) => (
        <p key={p} className="text-lg leading-relaxed text-soft">
          {p}
        </p>
      ))}
    </section>
  );
}

async function Form({ locale }: { locale: Locale }) {
  await connection();
  return <RequestLinkForm apiBase={publicApiBase()} locale={locale} purpose="delete" t={messages[locale].emailLink} />;
}
