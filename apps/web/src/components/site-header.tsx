import Link from "next/link";
import { LanguageSwitch } from "./language-switch";
import { messages, type Locale } from "@/lib/messages";

export function SiteHeader({ locale }: { locale: Locale }) {
  const t = messages[locale].nav;
  const links = [
    { href: `/${locale}/track-record`, label: t.trackRecord },
    { href: `/${locale}/methodology`, label: t.methodology },
    { href: `/${locale}/competitions`, label: t.competitions },
    { href: `/${locale}/verify`, label: t.verify },
  ];
  return (
    <header className="border-b border-border bg-nav">
      <a
        href="#content"
        className="sr-only rounded-sm bg-primary px-3 py-2 font-body-semibold text-on-primary focus:not-sr-only focus:absolute focus:left-4 focus:top-4"
      >
        {t.skip}
      </a>
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-6 gap-y-3 px-4 py-4">
        <Link href={`/${locale}`} className="flex items-center gap-2 font-display text-xl font-bold text-foreground">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden className="text-primary">
            <path d="M3 12h4l3-8 4 16 3-8h4" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          StatPulse
        </Link>
        <nav aria-label={t.menu} className="flex flex-wrap items-center gap-x-5 gap-y-2">
          {links.map((l) => (
            <Link key={l.href} href={l.href} className="py-2 text-base text-soft hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary">
              {l.label}
            </Link>
          ))}
          <LanguageSwitch locale={locale} label={t.switchLanguage} ariaLabel={t.switchLanguageLabel} />
        </nav>
      </div>
    </header>
  );
}
