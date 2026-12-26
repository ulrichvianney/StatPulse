"use client";
// Seul composant client de l'en-tête : il garde la page courante en changeant de langue.
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { Locale } from "@/lib/messages";

export function LanguageSwitch({ locale, label, ariaLabel }: { locale: Locale; label: string; ariaLabel: string }) {
  const other: Locale = locale === "fr" ? "en" : "fr";
  const path = usePathname() ?? `/${locale}`;
  const target = path.replace(/^\/(fr|en)(?=\/|$)/, `/${other}`);
  return (
    <Link
      href={target}
      hrefLang={other}
      lang={other}
      aria-label={ariaLabel}
      className="rounded-sm border border-border px-3 py-2 text-sm text-foreground hover:bg-surface focus-visible:outline-2 focus-visible:outline-primary"
    >
      {label}
    </Link>
  );
}
