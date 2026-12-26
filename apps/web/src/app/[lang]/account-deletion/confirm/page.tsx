import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { ConfirmDeletion } from "@/components/email-link";
import { Loading, Notice, PageTitle } from "@/components/ui";
import { hasLocale, messages, type Locale } from "@/lib/messages";
import { publicApiBase } from "@/lib/site";

// Page du lien reçu par e-mail : rien n'est supprimé avant le clic sur le bouton.
// Jamais indexée, et le jeton de l'adresse ne part pas en Referer.
export async function generateMetadata({ params }: PageProps<"/[lang]/account-deletion/confirm">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  return { title: messages[lang].deletion.confirmTitle, robots: { index: false, follow: false }, referrer: "no-referrer" };
}

export default async function ConfirmDeletionPage({ params, searchParams }: PageProps<"/[lang]/account-deletion/confirm">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang];
  return (
    <article className="grid max-w-3xl gap-6">
      <PageTitle title={t.deletion.confirmTitle} lead={t.deletion.confirmLead} />
      <Suspense fallback={<Loading text={t.common.loading} />}>
        <Confirm locale={lang} searchParams={searchParams} />
      </Suspense>
    </article>
  );
}

async function Confirm({ locale, searchParams }: { locale: Locale; searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  await connection();
  const { token } = await searchParams;
  const t = messages[locale].emailLink;
  if (typeof token !== "string" || token.length < 20) {
    return (
      <div className="grid gap-3">
        <Notice>{t.missing}</Notice>
        <Link href={`/${locale}/account-deletion`} className="text-primary underline">
          {t.newLink}
        </Link>
      </div>
    );
  }
  return <ConfirmDeletion apiBase={publicApiBase()} token={token} t={t} />;
}
