import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { TextPage } from "@/components/text-page";
import { hasLocale, locales, messages } from "@/lib/messages";
import { alternates } from "@/lib/site";

const DOCS = ["notice", "privacy", "terms"] as const;
type Doc = (typeof DOCS)[number];
const isDoc = (value: string): value is Doc => (DOCS as readonly string[]).includes(value);

export function generateStaticParams() {
  return locales.flatMap((lang) => DOCS.map((doc) => ({ lang, doc })));
}

export async function generateMetadata({ params }: PageProps<"/[lang]/legal/[doc]">): Promise<Metadata> {
  const { lang, doc } = await params;
  if (!hasLocale(lang) || !isDoc(doc)) return {};
  return { title: messages[lang].legal[doc].title, alternates: alternates(lang, `/legal/${doc}`) };
}

export default async function LegalPage({ params }: PageProps<"/[lang]/legal/[doc]">) {
  const { lang, doc } = await params;
  if (!hasLocale(lang) || !isDoc(doc)) notFound();
  const t = messages[lang].legal;
  return <TextPage title={t[doc].title} sections={t[doc].sections} draft={t.draft} />;
}
