// Bandeau « Démo » quand l'API rejoue des données (comme dans l'app).
import { getCompetitions } from "@/lib/api";
import { utcDate } from "@/lib/format";
import { fill, messages, type Locale } from "@/lib/messages";

export async function DemoBanner({ locale }: { locale: Locale }) {
  const res = await getCompetitions();
  if (res?.meta.mode !== "demo") return null;
  return (
    <p role="status" data-testid="demo-banner" className="bg-primary-soft px-4 py-2 text-center font-body-semibold text-sm text-primary">
      {fill(messages[locale].demo, { date: utcDate(res.meta.now, locale, true) })}
    </p>
  );
}
