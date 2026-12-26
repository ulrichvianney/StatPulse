// Calibration : tableau accessible (chiffres exacts) avec barres annoncé / observé.
import { widthClass } from "./ui";
import { integer, percent } from "@/lib/format";
import { fill, messages, type Locale } from "@/lib/messages";

export type CalibrationRow = { label: string; predicted: number; observed: number; count: number };

// sous ce nombre d'issues, une tranche est trop maigre pour conclure (même seuil que l'app)
export const MIN_BIN_COUNT = 30;

export function Calibration({ rows, locale, gap }: { rows: CalibrationRow[]; locale: Locale; gap?: string }) {
  const t = messages[locale].track;
  const low = rows.some((r) => r.count < MIN_BIN_COUNT);
  return (
    <section className="grid gap-3 rounded-card border border-border bg-surface p-5" aria-labelledby={`calib-${rows.length}-${gap ?? "live"}`}>
      <h3 id={`calib-${rows.length}-${gap ?? "live"}`} className="font-display text-xl font-semibold">
        {t.calibrationTitle}
      </h3>
      <p className="text-base text-muted">
        {t.calibrationLead}
        {gap ? ` ${fill(t.calibrationGap, { gap })}` : ""}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[480px] border-collapse text-left text-base">
          <thead>
            <tr className="text-sm text-muted">
              {t.calibrationHead.map((h) => (
                <th key={h} scope="col" className="border-b border-border py-2 pr-3 font-body-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              // effectif trop faible : couleurs atténuées mais contrastées (pas d'opacité, WCAG AA)
              <tr key={r.label} className={r.count < MIN_BIN_COUNT ? "text-faint" : ""}>
                <th scope="row" className={`border-b border-border py-2 pr-3 font-body-medium ${r.count < MIN_BIN_COUNT ? "text-faint" : "text-soft"}`}>
                  {r.label}
                </th>
                <td className="border-b border-border py-2 pr-3">
                  <div className="grid gap-1">
                    <span>{percent(r.predicted, locale)}</span>
                    <span aria-hidden className={`block h-1.5 rounded-bar ${r.count < MIN_BIN_COUNT ? "bg-border-strong" : "bg-draw"} ${widthClass(r.predicted)}`} />
                  </div>
                </td>
                <td className="border-b border-border py-2 pr-3">
                  <div className="grid gap-1">
                    <span className={`font-body-semibold ${r.count < MIN_BIN_COUNT ? "text-muted" : "text-foreground"}`}>{percent(r.observed, locale)}</span>
                    <span aria-hidden className={`block h-1.5 rounded-bar ${r.count < MIN_BIN_COUNT ? "bg-border-strong" : "bg-primary"} ${widthClass(r.observed)}`} />
                  </div>
                </td>
                <td className="border-b border-border py-2 text-muted">{integer(r.count, locale)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {low ? <p className="text-sm text-faint">{fill(t.calibrationLow, { min: MIN_BIN_COUNT })}</p> : null}
    </section>
  );
}
