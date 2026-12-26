"use client";
// Page introuvable, dans la langue de l'adresse (la page 404 ne reçoit pas les paramètres).
import Link from "next/link";
import { useParams } from "next/navigation";
import { defaultLocale, hasLocale, messages } from "@/lib/messages";

export default function NotFound() {
  const { lang } = useParams<{ lang?: string }>();
  const locale = lang && hasLocale(lang) ? lang : defaultLocale;
  const t = messages[locale].notFound;
  return (
    <div className="grid gap-4">
      <h1 className="font-display text-3xl font-bold">{t.title}</h1>
      <p className="text-lg text-soft">{t.body}</p>
      <Link href={`/${locale}`} className="text-primary underline-offset-4 hover:underline">
        {t.back}
      </Link>
    </div>
  );
}
