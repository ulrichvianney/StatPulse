import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { TextPage } from "@/components/text-page";
import { hasLocale, messages } from "@/lib/messages";
import { alternates } from "@/lib/site";

export async function generateMetadata({ params }: PageProps<"/[lang]/responsible-gaming">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  const t = messages[lang].responsible;
  return { title: t.title, description: t.lead, alternates: alternates(lang, "/responsible-gaming") };
}

export default async function ResponsibleGamingPage({ params }: PageProps<"/[lang]/responsible-gaming">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang].responsible;
  return <TextPage title={t.title} lead={t.lead} sections={t.sections} />;
}
