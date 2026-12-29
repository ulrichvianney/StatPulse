import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { LegalVersions } from "@/components/legal-versions";
import { TextPage } from "@/components/text-page";
import { isLegalDoc, LEGAL_DOCS, legalSections } from "@/lib/legal";
import { hasLocale, locales, messages } from "@/lib/messages";
import { alternates } from "@/lib/site";

export function generateStaticParams() {
  return locales.flatMap((lang) => LEGAL_DOCS.map((doc) => ({ lang, doc })));
}

export async function generateMetadata({ params }: PageProps<"/[lang]/legal/[doc]">): Promise<Metadata> {
  const { lang, doc } = await params;
  if (!hasLocale(lang) || !isLegalDoc(doc)) return {};
  return { title: messages[lang].legal[doc].title, alternates: alternates(lang, `/legal/${doc}`) };
}

export default async function LegalPage({ params }: PageProps<"/[lang]/legal/[doc]">) {
  const { lang, doc } = await params;
  if (!hasLocale(lang) || !isLegalDoc(doc)) notFound();
  const t = messages[lang].legal;
  return (
    <TextPage title={t[doc].title} sections={legalSections(lang, doc)} draft={t.draft}>
      <LegalVersions lang={lang} doc={doc} current={null} />
    </TextPage>
  );
}
