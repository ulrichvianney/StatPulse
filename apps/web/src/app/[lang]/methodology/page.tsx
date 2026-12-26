import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { TextPage } from "@/components/text-page";
import { hasLocale, messages } from "@/lib/messages";
import { alternates } from "@/lib/site";

export async function generateMetadata({ params }: PageProps<"/[lang]/methodology">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  const t = messages[lang].methodology;
  return { title: t.title, description: t.lead, alternates: alternates(lang, "/methodology") };
}

export default async function MethodologyPage({ params }: PageProps<"/[lang]/methodology">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang].methodology;
  return <TextPage title={t.title} lead={t.lead} sections={t.sections} />;
}
