import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { PageTitle } from "@/components/ui";
import { COMPETITIONS } from "@/lib/competitions";
import { hasLocale, messages } from "@/lib/messages";
import { alternates } from "@/lib/site";

export async function generateMetadata({ params }: PageProps<"/[lang]/competitions">): Promise<Metadata> {
  const { lang } = await params;
  if (!hasLocale(lang)) return {};
  const t = messages[lang].competitions;
  return { title: t.title, description: t.lead, alternates: alternates(lang, "/competitions") };
}

export default async function CompetitionsPage({ params }: PageProps<"/[lang]/competitions">) {
  const { lang } = await params;
  if (!hasLocale(lang)) notFound();
  const t = messages[lang].competitions;
  return (
    <>
      <PageTitle title={t.title} lead={t.lead} />
      <ul className="grid gap-3 sm:grid-cols-2">
        {COMPETITIONS.map((c) => (
          <li key={c.slug}>
            <Link
              href={`/${lang}/competitions/${c.slug}`}
              className="block rounded-card border border-border bg-surface p-5 font-display text-xl font-semibold hover:border-border-strong focus-visible:outline-2 focus-visible:outline-primary"
            >
              {c.name[lang]}
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
