import type { Metadata } from "next";
import { Inter, Space_Grotesk } from "next/font/google";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import "../globals.css";
import { DemoBanner } from "@/components/demo-banner";
import { SiteFooter } from "@/components/site-footer";
import { SiteHeader } from "@/components/site-header";
import { hasLocale, locales, messages } from "@/lib/messages";
import { SITE_URL } from "@/lib/site";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const spaceGrotesk = Space_Grotesk({ subsets: ["latin"], variable: "--font-space-grotesk", weight: ["600", "700"], display: "swap" });

export function generateStaticParams() {
  return locales.map((lang) => ({ lang }));
}

export async function generateMetadata({ params }: LayoutProps<"/[lang]">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  const t = messages[lang].meta;
  return {
    metadataBase: new URL(SITE_URL),
    title: { default: t.defaultTitle, template: `%s · ${t.siteName}` },
    description: t.description,
    openGraph: { siteName: t.siteName, locale: lang === "fr" ? "fr_FR" : "en_GB", type: "website" },
  };
}

export default async function LocaleLayout({ children, params }: LayoutProps<"/[lang]">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  return (
    <html lang={lang} className={`${inter.variable} ${spaceGrotesk.variable}`}>
      <body className="min-h-dvh bg-background font-body text-base text-foreground antialiased">
        <Suspense fallback={null}>
          <DemoBanner locale={lang} />
        </Suspense>
        <SiteHeader locale={lang} />
        <main id="content" className="mx-auto grid max-w-5xl gap-10 px-4 py-10">
          {children}
        </main>
        <SiteFooter locale={lang} />
      </body>
    </html>
  );
}
