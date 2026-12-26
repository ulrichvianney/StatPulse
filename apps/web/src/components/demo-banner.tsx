// Bandeau « Démo » quand l'API rejoue des données (comme dans l'app). L'heure simulée est
// affichée dans le fuseau du lecteur.
import { getCompetitions } from "@/lib/api";
import { messages, type Locale } from "@/lib/messages";
import { LocalTime } from "./local-time";

export async function DemoBanner({ locale }: { locale: Locale }) {
  const res = await getCompetitions();
  if (res?.meta.mode !== "demo") return null;
  const [before, after = ""] = messages[locale].demo.split("{date}");
  return (
    <p role="status" data-testid="demo-banner" className="bg-primary-soft px-4 py-2 text-center font-body-semibold text-sm text-primary">
      {before}
      <LocalTime iso={res.meta.now} locale={locale} format="long" />
      {after}
    </p>
  );
}
