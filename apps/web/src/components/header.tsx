"use client";

import { useEffect } from "react";
import { useLocaleStore, useMessages } from "@/stores/locale";

export function Header() {
  const { locale, toggleLocale } = useLocaleStore();
  const t = useMessages();

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  return (
    <header className="flex items-start justify-between gap-4">
      <div>
        <h1 className="text-xl font-bold">{t.title}</h1>
        <p className="text-muted">{t.tagline}</p>
      </div>
      <button
        type="button"
        onClick={toggleLocale}
        aria-label={t.switchLanguage}
        className="cursor-pointer rounded-sm border border-border px-3 py-2 text-sm hover:bg-surface focus-visible:outline-2 focus-visible:outline-primary"
      >
        {locale === "fr" ? "EN" : "FR"}
      </button>
    </header>
  );
}
