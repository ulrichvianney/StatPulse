"use client";
import { fill, formatDate, Page, Section, State, Table, Td, useLoad, useT } from "@/components/admin/ui";
import { adminApi } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

export default function AdminHealthPage() {
  const t = useT();
  const locale = useAdmin((s) => s.locale);
  const health = useLoad(() => adminApi.GET("/v1/admin/health"));
  const h = health.data;
  const jobRows = (jobs: NonNullable<typeof h>["jobs"]) =>
    jobs.map((j) => (
      <tr key={j.job_name}>
        <Td>{j.job_name}</Td>
        <Td>
          <span className={j.status === "success" ? "text-positive" : j.status === "running" ? "text-soft" : "text-negative"}>{j.status}</span>
        </Td>
        <Td>{formatDate(j.started_at, locale)}</Td>
        <Td>{formatDate(j.finished_at, locale)}</Td>
        <Td>{j.failures_24h}</Td>
        <Td>{j.error ?? "–"}</Td>
      </tr>
    ));
  return (
    <Page title={t.health.title}>
      <State load={health}>
        {h ? (
          <>
            <div className="grid gap-4 md:grid-cols-3" data-testid="health">
              <Section title={t.health.services}>
                <ul className="grid gap-1 text-sm">
                  {h.services.map((svc) => (
                    <li key={svc.name} className="flex justify-between gap-2">
                      <span>{svc.name}{svc.detail ? ` (${svc.detail})` : ""}</span>
                      <span className={svc.ok ? "text-positive" : "text-negative"}>{svc.ok ? "OK" : "KO"}</span>
                    </li>
                  ))}
                  <li className="flex justify-between gap-2 text-muted">
                    <span>{t.health.mode}</span>
                    <span>{h.mode}</span>
                  </li>
                  <li className="flex justify-between gap-2 text-muted">
                    <span>{t.health.now}</span>
                    <span>{formatDate(h.now, locale)}</span>
                  </li>
                </ul>
              </Section>
              <Section title={t.health.switches}>
                <ul className="grid gap-1 text-sm">
                  {Object.entries(h.switches).map(([name, on]) => (
                    <li key={name} className="flex justify-between gap-2">
                      <span>{name}</span>
                      <span className={on ? "text-positive" : "text-muted"}>{on ? t.common.yes : t.common.no}</span>
                    </li>
                  ))}
                </ul>
              </Section>
              <Section title={t.health.quota}>
                {h.quota ? (
                  <div className="grid gap-1 text-sm">
                    <p>{fill(t.health.quotaLine, { remaining: h.quota.remaining, limit: h.quota.daily_limit, reserve: h.quota.reserve })}</p>
                    {h.quota.blocked ? <p className="text-negative">{t.health.quotaBlocked}</p> : null}
                  </div>
                ) : (
                  <p className="text-sm text-muted">–</p>
                )}
              </Section>
            </div>
            <Section title={t.health.paused} testId="paused">
              {h.paused.length ? (
                <Table head={t.health.head}>{jobRows(h.paused)}</Table>
              ) : (
                <p className="text-sm text-muted">{t.health.noPaused}</p>
              )}
            </Section>
            <Section title={t.health.jobs}>
              <Table head={t.health.head} empty={!h.jobs.length}>
                {jobRows(h.jobs)}
              </Table>
            </Section>
          </>
        ) : null}
      </State>
    </Page>
  );
}
