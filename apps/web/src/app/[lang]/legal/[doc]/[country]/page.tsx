// Version d'un document légal pour un pays (#97) : version générale puis dispositions du pays.
// Un pays sans version propre est renvoyé vers la version générale, et une adresse en majuscules
// vers l'adresse en minuscules : par le proxy (vrais 307 et 308, src/proxy.ts) ; les redirections
// de la page ne servent que de filet (avec le pré-rendu partiel, elles partent dans le flux).
import type { Metadata } from "next";
import { notFound, permanentRedirect, redirect } from "next/navigation";
import { LegalVersions } from "@/components/legal-versions";
import { TextPage } from "@/components/text-page";
import { isLegalDoc, LEGAL_COUNTRIES, LEGAL_DOCS, legalCountry, legalPath, legalSections } from "@/lib/legal";
import { hasLocale, locales, messages } from "@/lib/messages";
import { alternates } from "@/lib/site";

export function generateStaticParams() {
  return locales.flatMap((lang) =>
    LEGAL_DOCS.flatMap((doc) => LEGAL_COUNTRIES.map((country) => ({ lang, doc, country: country.toLowerCase() }))),
  );
}

export async function generateMetadata({ params }: PageProps<"/[lang]/legal/[doc]/[country]">): Promise<Metadata> {
  const { lang, doc, country } = await params;
  const code = legalCountry(country);
  if (!hasLocale(lang) || !isLegalDoc(doc) || !code) return {};
  const t = messages[lang].legal;
  return {
    title: `${t[doc].title} · ${t.countries.byCountry[code].name}`,
    alternates: alternates(lang, `/legal/${doc}/${code.toLowerCase()}`),
  };
}

export default async function LegalCountryPage({ params }: PageProps<"/[lang]/legal/[doc]/[country]">) {
  const { lang, doc, country } = await params;
  if (!hasLocale(lang) || !isLegalDoc(doc) || !/^[a-z]{2}$/i.test(country)) notFound();
  const code = legalCountry(country);
  if (!code) redirect(legalPath(lang, doc)); // pas de version propre : version générale
  if (country !== code.toLowerCase()) permanentRedirect(legalPath(lang, doc, code)); // adresse canonique
  const t = messages[lang].legal;
  return (
    <TextPage title={`${t[doc].title} · ${t.countries.byCountry[code].name}`} sections={legalSections(lang, doc, code)} draft={t.draft}>
      <LegalVersions lang={lang} doc={doc} current={code} />
    </TextPage>
  );
}
