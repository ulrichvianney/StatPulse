import Link from "next/link";
import { messages } from "@/lib/messages";

// Page introuvable (la langue n'est pas connue ici : textes en français, lien vers l'accueil)
export default function NotFound() {
  const t = messages.fr.notFound;
  return (
    <div className="grid gap-4">
      <h1 className="font-display text-3xl font-bold">{t.title}</h1>
      <p className="text-lg text-soft">{t.body}</p>
      <Link href="/fr" className="text-primary underline-offset-4 hover:underline">
        {t.back}
      </Link>
    </div>
  );
}
