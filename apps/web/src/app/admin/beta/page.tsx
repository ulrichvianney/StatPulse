"use client";
// Tableau de bord de la bêta (docs/adr/0017) : testeurs actifs, pronostics publiés, calibration
// réelle avec le message de volume insuffisant (chiffres provisoires, tranches maigres estompées),
// retours.
import Link from "next/link";
import { fill, formatDate, Page, Section, State, Table, Td, useLoad, useT } from "@/components/admin/ui";
import { MIN_BIN_COUNT } from "@/components/calibration";
import { adminApi } from "@/lib/admin-api";
import { decimal, integer, utcDate } from "@/lib/format";
import { useAdmin } from "@/stores/admin";

function Stat({ label, value, testId }: { label: string; value: string; testId: string }) {
  return (
    <div className="grid gap-0.5">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="font-display text-2xl font-semibold" data-testid={testId}>
        {value}
      </dd>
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
  const n = (x: number) => integer(x, locale);
  const pct = (x: number | null | undefined) =>
    x == null ? "–" : new Intl.NumberFormat(locale === "fr" ? "fr-FR" : "en-GB", { style: "percent", maximumFractionDigits: 1 }).format(x);
  const day = (x: string | null | undefined) => (x ? utcDate(x, locale) : "–");
  return (
    <Page title={b.title} lead={b.lead}>
      <State load={beta}>
        {d ? (
          <>
            <ul className="grid gap-1 text-sm sm:max-w-md" data-testid="beta-clock">
              <Line label={b.mode} value={d.mode} />
              <Line label={b.now} value={formatDate(d.now, locale)} />
            </ul>
            <div className="grid gap-4 md:grid-cols-2" data-testid="beta">
              <Section title={b.testers} testId="beta-testers">
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                  <Stat label={b.accounts} value={n(d.testers.accounts)} testId="beta-accounts" />
                  <Stat label={b.active24h} value={n(d.testers.active_24h)} testId="beta-active-24h" />
                  <Stat label={b.active7d} value={n(d.testers.active_7d)} testId="beta-active-7d" />
                  <Stat label={b.withDevice} value={n(d.testers.with_device)} testId="beta-with-device" />
                  <Stat label={b.vip} value={n(d.testers.vip)} testId="beta-vip" />
                </dl>
                <p className="text-xs text-faint">{b.activeNote}</p>
              </Section>
              <Section title={b.predictions} testId="beta-predictions">
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                  <Stat label={b.published} value={n(d.predictions.published)} testId="beta-published" />
                  <Stat label={b.published7d} value={n(d.predictions.published_7d)} testId="beta-published-7d" />
                  <Stat label={b.cancelled} value={n(d.predictions.cancelled)} testId="beta-cancelled" />
                </dl>
                <ul className="grid gap-1 text-sm">
                  <Line label={b.lastPublished} value={formatDate(d.predictions.last_published_at, locale)} />
                  <Line label={b.lastSealed} value={day(d.predictions.last_sealed_day)} />
                  <Line label={b.lastExternal} value={day(d.predictions.last_external_day)} />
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
                {fill(b.summary, {
                  settled: n(d.track_record.settled),
                  logLoss: d.track_record.log_loss == null ? "–" : decimal(d.track_record.log_loss, locale, 4),
                  hit: pct(d.track_record.favourite_win_rate),
                })}
              </p>
              <Table head={b.calibrationHead} empty={!d.track_record.calibration.length}>
                {d.track_record.calibration.map((c) => (
                  // tranche maigre : estompée, comme sur le track record public
                  <tr key={c.range.join("-")} className={c.count < MIN_BIN_COUNT ? "text-faint" : ""}>
                    <Td>{`${pct(c.range[0])} – ${pct(c.range[1])}`}</Td>
                    <Td>{n(c.count)}</Td>
                    <Td>{pct(c.mean_predicted)}</Td>
                    <Td>{pct(c.observed_rate)}</Td>
                  </tr>
                ))}
              </Table>
              {d.track_record.calibration.some((c) => c.count < MIN_BIN_COUNT) ? (
                <p className="text-sm text-faint">{fill(b.calibrationLow, { min: MIN_BIN_COUNT })}</p>
              ) : null}
            </Section>
            <Section title={b.feedback} testId="beta-feedback">
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                <Stat label={b.feedbackTotal} value={n(d.feedback.total)} testId="beta-feedback-total" />
                <Stat label={b.feedback7d} value={n(d.feedback.last_7d)} testId="beta-feedback-7d" />
                <Stat label={b.withScreenshot} value={n(d.feedback.with_screenshot)} testId="beta-with-screenshot" />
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
