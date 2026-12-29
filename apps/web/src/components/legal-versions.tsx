// Liens entre la version générale d'un document légal et ses versions par pays (#97).
import Link from "next/link";
import { LEGAL_COUNTRIES, type LegalCountry, type LegalDoc, legalPath } from "@/lib/legal";
import { type Locale, messages } from "@/lib/messages";

export function LegalVersions({ lang, doc, current }: { lang: Locale; doc: LegalDoc; current: LegalCountry | null }) {
  const t = messages[lang].legal.countries;
  const link = "text-primary underline underline-offset-4";
  return (
    <nav aria-labelledby="legal-versions-title" className="grid gap-2 border-t border-border pt-6" data-testid="legal-versions">
      <h2 id="legal-versions-title" className="font-display text-xl font-semibold">
        {t.versions}
      </h2>
      <ul className="flex flex-wrap gap-x-5 gap-y-2 text-lg">
        {current ? (
          <li>
            <Link href={legalPath(lang, doc)} className={link}>
              {t.general}
            </Link>
          </li>
        ) : null}
        {LEGAL_COUNTRIES.filter((c) => c !== current).map((c) => (
          <li key={c}>
            <Link href={legalPath(lang, doc, c)} className={link}>
              {t.byCountry[c].name}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
