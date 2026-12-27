"use client";
// Tableau de bord de la bêta (docs/adr/0017) : testeurs actifs, pronostics publiés, calibration
// réelle avec le message de volume insuffisant, retours.
import Link from "next/link";
import { fill, formatDate, Page, Section, State, Table, Td, useLoad, useT } from "@/components/admin/ui";
import { adminApi } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="grid gap-0.5">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="font-display text-2xl font-semibold">{value}</dd>
    </div>
  );
}

function Line({ label, value }: { label: string; value: string }) {
  return (
    <li className="flex justify-between gap-3">
      <span className="text-muted">{label}</span>
      <span className="text-right">{value}</span>
    </li>
  );
}

export default function AdminBetaPage() {
  const t = useT();
  const b = t.beta;
  const locale = useAdmin((s) => s.locale);
  const beta = useLoad(() => adminApi.GET("/v1/admin/beta"));
  const d = beta.data;
  const tag = locale === "fr" ? "fr-FR" : "en-GB";
  const pct = (x: number | null | undefined) => (x == null ? "–" : new Intl.NumberFormat(tag, { style: "percent", maximumFractionDigits: 1 }).format(x));
  const decimal = (x: number | null | undefined) => (x == null ? "–" : new Intl.NumberFormat(tag, { minimumFractionDigits: 4, maximumFractionDigits: 4 }).format(x));
  return (
    <Page title={b.title} lead={b.lead}>
      <State load={beta}>
        {d ? (
          <>
            <div className="grid gap-4 md:grid-cols-2" data-testid="beta">
              <Section title={b.testers} testId="beta-testers">
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                  <Stat label={b.accounts} value={d.testers.accounts} />
                  <Stat label={b.active24h} value={d.testers.active_24h} />
                  <Stat label={b.active7d} value={d.testers.active_7d} />
                  <Stat label={b.withDevice} value={d.testers.with_device} />
                  <Stat label={b.vip} value={d.testers.vip} />
                </dl>
                <p className="text-xs text-faint">{b.activeNote}</p>
              </Section>
              <Section title={b.predictions} testId="beta-predictions">
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                  <Stat label={b.published} value={d.predictions.published} />
                  <Stat label={b.published7d} value={d.predictions.published_7d} />
                  <Stat label={b.cancelled} value={d.predictions.cancelled} />
                </dl>
                <ul className="grid gap-1 text-sm">
                  <Line label={b.lastPublished} value={formatDate(d.predictions.last_published_at, locale)} />
                  <Line label={b.lastSealed} value={d.predictions.last_sealed_day ?? "–"} />
                  <Line label={b.lastExternal} value={d.predictions.last_external_day ?? "–"} />
                </ul>
              </Section>
            </div>
            <Section title={b.calibration} testId="beta-calibration">
              {!d.track_record.enough_data ? (
                <p role="status" className="rounded-sm border border-warning px-3 py-2 text-sm text-warning" data-testid="beta-not-enough">
                  {fill(b.notEnough, { settled: d.track_record.settled, min: d.track_record.min_settled })}
                </p>
              ) : null}
              <p className="text-sm text-soft">
                {fill(b.summary, { settled: d.track_record.settled, logLoss: decimal(d.track_record.log_loss), hit: pct(d.track_record.favourite_win_rate) })}
              </p>
              <Table head={b.calibrationHead} empty={!d.track_record.calibration.length}>
                {d.track_record.calibration.map((c) => (
                  <tr key={c.range.join("-")}>
                    <Td>{`${pct(c.range[0])} – ${pct(c.range[1])}`}</Td>
                    <Td>{c.count}</Td>
                    <Td>{pct(c.mean_predicted)}</Td>
                    <Td>{pct(c.observed_rate)}</Td>
                  </tr>
                ))}
              </Table>
            </Section>
            <Section title={b.feedback} testId="beta-feedback">
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                <Stat label={b.feedbackTotal} value={d.feedback.total} />
                <Stat label={b.feedback7d} value={d.feedback.last_7d} />
                <Stat label={b.withScreenshot} value={d.feedback.with_screenshot} />
              </dl>
              <Link href="/admin/feedback" className="w-fit text-sm text-primary underline underline-offset-2">
                {b.seeFeedback}
              </Link>
            </Section>
          </>
        ) : null}
      </State>
    </Page>
  );
}
