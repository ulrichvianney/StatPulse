import Link from "next/link";
import { messages, type Locale } from "@/lib/messages";

export function SiteFooter({ locale }: { locale: Locale }) {
  const t = messages[locale].footer;
  const links = [
    { href: `/${locale}/legal/notice`, label: t.notice },
    { href: `/${locale}/legal/privacy`, label: t.privacy },
    { href: `/${locale}/legal/terms`, label: t.terms },
    { href: `/${locale}/responsible-gaming`, label: t.responsible },
    { href: `/${locale}/account-deletion`, label: t.deletion },
    { href: `/${locale}/support`, label: t.support },
  ];
  return (
    <footer className="mt-16 border-t border-border bg-nav">
      <div className="mx-auto grid max-w-5xl gap-4 px-4 py-8 text-sm text-faint">
        <p className="text-base text-soft">
          <strong className="font-body-semibold">{t.adults}</strong> {t.informative}
        </p>
        <nav aria-label={t.legal} className="flex flex-wrap gap-x-5 gap-y-2">
          {links.map((l) => (
            <Link key={l.href} href={l.href} className="py-1 text-muted underline-offset-4 hover:text-foreground hover:underline">
              {l.label}
            </Link>
          ))}
        </nav>
        <p>{t.cookies}</p>
      </div>
    </footer>
  );
}
