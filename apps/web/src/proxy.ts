// Adresses sans langue (ex. « / », « /track-record ») : redirection vers /fr ou /en selon la
// langue préférée du navigateur. Le back-office, les fichiers et les routes techniques passent.
// Pages légales par pays (#97) : un pays sans version propre va vers la version générale (307),
// une adresse en majuscules vers l'adresse en minuscules (308).
import { NextResponse, type NextRequest } from "next/server";
import { LEGAL_DOCS, legalCountry } from "@/lib/legal";
import { LOCALES, preferredLocale } from "@/lib/negotiate";

const LEGAL_COUNTRY_PATH = new RegExp(`^/(${LOCALES.join("|")})/legal/(${LEGAL_DOCS.join("|")})/([A-Za-z]{2})/?$`);

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const legal = LEGAL_COUNTRY_PATH.exec(pathname);
  if (legal) {
    const [, lang, doc, country] = legal;
    const code = legalCountry(country);
    if (code && country === code.toLowerCase()) return;
    const url = request.nextUrl.clone();
    url.pathname = code ? `/${lang}/legal/${doc}/${code.toLowerCase()}` : `/${lang}/legal/${doc}`;
    return NextResponse.redirect(url, code ? 308 : 307);
  }
  if (LOCALES.some((l) => pathname === `/${l}` || pathname.startsWith(`/${l}/`))) return;
  const url = request.nextUrl.clone();
  url.pathname = `/${preferredLocale(request.headers.get("accept-language"))}${pathname === "/" ? "" : pathname}`;
  const response = NextResponse.redirect(url);
  response.headers.set("Vary", "Accept-Language"); // la cible dépend de la langue du navigateur
  return response;
}

export const config = {
  // préfixes exclus suivis de « / » ou de la fin : `/administration` est bien redirigé
  matcher: ["/((?!(?:_next|admin|api|downloads)(?:/|$)|.*\\..*).*)"],
};
