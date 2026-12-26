// Adresses sans langue (ex. « / », « /track-record ») : redirection vers /fr ou /en selon la
// langue préférée du navigateur. Le back-office, les fichiers et les routes techniques passent.
import { NextResponse, type NextRequest } from "next/server";
import { LOCALES, preferredLocale } from "@/lib/negotiate";

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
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
