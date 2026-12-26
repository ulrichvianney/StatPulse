import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { TextPage } from "@/components/text-page";
import { hasLocale, messages } from "@/lib/messages";
import { alternates } from "@/lib/site";

// Page exigée par Google Play : supprimer son compte sans installer l'app.
export async function generateMetadata({ params }: PageProps<"/[lang]/account-deletion">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  const t = messages[lang].deletion;
  return { title: t.title, description: t.lead, alternates: alternates(lang, "/account-deletion") };
}

export default async function AccountDeletionPage({ params }: PageProps<"/[lang]/account-deletion">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang].deletion;
  return <TextPage title={t.title} lead={t.lead} sections={t.sections} draft={messages[lang].legal.draft} />;
}
