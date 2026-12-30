import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { Suspense } from "react";
import { Loading } from "@/components/ui";
import { TextPage } from "@/components/text-page";
import { fill, hasLocale, messages, type Locale } from "@/lib/messages";
import { alternates, supportEmail } from "@/lib/site";

// Page d'assistance : URL d'assistance exigée par Apple (fiches `apple/<langue>/support_url.txt`).
export async function generateMetadata({ params }: PageProps<"/[lang]/support">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  const t = messages[lang].support;
  return { title: t.title, description: t.lead, alternates: alternates(lang, "/support") };
}

export default async function SupportPage({ params }: PageProps<"/[lang]/support">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang];
  const links = [
    { href: `/${lang}/account-deletion`, label: t.footer.deletion },
    { href: `/${lang}/responsible-gaming`, label: t.footer.responsible },
    { href: `/${lang}/legal/terms`, label: t.footer.terms },
    { href: `/${lang}/legal/privacy`, label: t.footer.privacy },
  ];
  return (
    <TextPage title={t.support.title} lead={t.support.lead} sections={t.support.sections}>
      <section className="grid gap-3" aria-labelledby="support-contact">
        <h2 id="support-contact" className="font-display text-2xl font-bold">
          {t.support.contactTitle}
        </h2>
        <Suspense fallback={<Loading text={t.common.loading} />}>
          <Contact locale={lang} />
        </Suspense>
      </section>
      <section className="grid gap-3" aria-labelledby="support-links">
        <h2 id="support-links" className="font-display text-2xl font-bold">
          {t.support.linksTitle}
        </h2>
        <ul className="grid gap-2 text-lg">
          {links.map((l) => (
            <li key={l.href}>
              <Link href={l.href} className="text-primary underline underline-offset-4 hover:text-foreground">
                {l.label}
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </TextPage>
  );
}

/** Adresse lue au moment de la requête : l'image du site est la même pour tous les domaines. */
async function Contact({ locale }: { locale: Locale }) {
  await connection();
  const t = messages[locale].support;
  const email = supportEmail();
  if (!email) return <p className="text-lg leading-relaxed text-soft">{t.contactPending}</p>;
  const [before, after] = fill(t.contact, { email: "\u0000" }).split("\u0000");
  return (
    <p className="text-lg leading-relaxed text-soft" data-testid="support-email">
      {before}
      <a href={`mailto:${email}`} className="text-primary underline underline-offset-4 hover:text-foreground">
        {email}
      </a>
      {after}
    </p>
  );
}
