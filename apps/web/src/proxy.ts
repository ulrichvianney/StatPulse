// Adresses sans langue (ex. « / », « /track-record ») : redirection vers /fr ou /en selon la
// langue préférée du navigateur. Le back-office, les fichiers et les routes techniques passent.
import { NextResponse, type NextRequest } from "next/server";
import { LOCALES, preferredLocale } from "@/lib/negotiate";

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (LOCALES.some((l) => pathname === `/${l}` || pathname.startsWith(`/${l}/`))) return;
  const url = request.nextUrl.clone();
  url.pathname = `/${preferredLocale(request.headers.get("accept-language"))}${pathname === "/" ? "" : pathname}`;
  return NextResponse.redirect(url);
}

export const config = {
  matcher: ["/((?!_next|admin|api|favicon.ico|robots.txt|sitemap.xml|downloads|.*\\..*).*)"],
};
