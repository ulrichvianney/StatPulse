import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { RequestLinkForm, ResetPasswordForm } from "@/components/email-link";
import { Loading, PageTitle } from "@/components/ui";
import { hasLocale, messages, type Locale } from "@/lib/messages";
import { publicApiBase } from "@/lib/site";

// Mot de passe oublié : sans jeton, demande d'un lien ; avec le jeton du lien reçu, nouveau
// mot de passe (docs/adr/0014-e-mails-transactionnels.md). Jamais indexée, pas de Referer.
export async function generateMetadata({ params }: PageProps<"/[lang]/reset-password">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  return { title: messages[lang].resetPassword.title, robots: { index: false, follow: false }, referrer: "no-referrer" };
}

export default async function ResetPasswordPage({ params, searchParams }: PageProps<"/[lang]/reset-password">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang];
  return (
    <article className="grid max-w-3xl gap-6">
      <PageTitle title={t.resetPassword.title} />
      <Suspense fallback={<Loading text={t.common.loading} />}>
        <Body locale={lang} searchParams={searchParams} />
      </Suspense>
    </article>
  );
}

async function Body({ locale, searchParams }: { locale: Locale; searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  await connection();
  const { token } = await searchParams;
  const t = messages[locale];
  if (typeof token !== "string" || token.length < 20) {
    return (
      <div className="grid gap-4">
        <p className="text-lg leading-relaxed text-soft">{t.resetPassword.requestLead}</p>
        <RequestLinkForm apiBase={publicApiBase()} locale={locale} purpose="reset" t={t.emailLink} />
      </div>
    );
  }
  return (
    <div className="grid gap-4">
      <p className="text-lg leading-relaxed text-soft">{t.resetPassword.lead}</p>
      <ResetPasswordForm apiBase={publicApiBase()} token={token} t={t.emailLink} />
    </div>
  );
}
