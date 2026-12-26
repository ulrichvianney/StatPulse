"use client";
import { useState, type FormEvent } from "react";
import { Button, Feedback, Field, fill, formatDate, inputClass, Page, ReasonForm, Section, State, Table, Td, useCanWrite, useLoad, useT } from "@/components/admin/ui";
import { adminApi, errorText } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

type Filter = { seq?: number; fixture_id?: number };
type Pending = { seq: number; mode: "cancel" | "supersede" } | null;

export default function AdminJournalPage() {
  const t = useT();
  const locale = useAdmin((s) => s.locale);
  const canWrite = useCanWrite("operator");
  const [filter, setFilter] = useState<Filter>({});
  const entries = useLoad(() => adminApi.GET("/v1/admin/ledger/entries", { params: { query: { ...filter, limit: 100 } } }), [filter]);
  const days = useLoad(() => adminApi.GET("/v1/admin/ledger/days"));
  const [pending, setPending] = useState<Pending>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const search = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const seq = Number(form.get("seq")) || undefined;
    const fixture = Number(form.get("fixture")) || undefined;
    setFilter({ seq, fixture_id: fixture });
  };

  const act = async (reason: string) => {
    if (!pending) return;
    const options = { params: { path: { seq: pending.seq } }, body: { reason } };
    const result =
      pending.mode === "cancel"
        ? await adminApi.POST("/v1/admin/ledger/{seq}/cancel", options)
        : await adminApi.POST("/v1/admin/ledger/{seq}/supersede", options);
    if (result.data) {
      setMessage({ ok: true, text: `${t.common.done} (${result.data.entry_type} #${result.data.seq})` });
      setPending(null);
      entries.reload();
    } else {
      setMessage({ ok: false, text: errorText(result.error, t.common.error) });
    }
  };

  return (
    <Page title={t.journal.title} lead={t.journal.lead}>
      <Section title={t.journal.search} testId="ledger">
        <form onSubmit={search} className="flex flex-wrap items-end gap-3">
          <Field label={t.journal.seq}>
            <input name="seq" inputMode="numeric" className={inputClass} />
          </Field>
          <Field label={t.journal.fixture}>
            <input name="fixture" inputMode="numeric" className={inputClass} />
          </Field>
          <Button type="submit">{t.journal.search}</Button>
        </form>
        {!canWrite ? <p className="text-sm text-muted">{t.common.readOnly}</p> : null}
        <Feedback message={message} />
        {pending ? (
          <ReasonForm
            testId="reason-form"
            prompt={fill(pending.mode === "cancel" ? t.journal.confirmCancel : t.journal.confirmSupersede, { seq: pending.seq })}
            submitLabel={pending.mode === "cancel" ? t.journal.cancelAction : t.journal.supersedeAction}
            onSubmit={act}
            onCancel={() => setPending(null)}
          />
        ) : null}
        <State load={entries}>
          <Table head={t.journal.head} empty={!entries.data?.length}>
            {entries.data?.map((e) => {
              const correctable = canWrite && e.corrected_by == null && (e.entry_type === "publish" || e.entry_type === "supersede");
              return (
                <tr key={e.seq} data-testid={`ledger-${e.seq}`}>
                  <Td>{e.seq}</Td>
                  <Td>{e.entry_type}</Td>
                  <Td>{e.fixture_id ?? "–"}</Td>
                  <Td>{e.references_seq ?? "–"}</Td>
                  <Td>{e.reason ?? "–"}</Td>
                  <Td>{formatDate(e.created_at, locale)}</Td>
                  <Td>{e.corrected_by ?? "–"}</Td>
                  <Td>
                    {correctable ? (
                      <div className="flex flex-wrap gap-2">
                        <Button kind="danger" onClick={() => setPending({ seq: e.seq, mode: "cancel" })} testId={`cancel-${e.seq}`}>
                          {t.journal.cancelAction}
                        </Button>
                        <Button kind="ghost" onClick={() => setPending({ seq: e.seq, mode: "supersede" })}>
                          {t.journal.supersedeAction}
                        </Button>
                      </div>
                    ) : (
                      "–"
                    )}
                  </Td>
                </tr>
              );
            })}
          </Table>
        </State>
      </Section>
      <Section title={t.journal.days}>
        <State load={days}>
          <Table head={t.journal.daysHead} empty={!days.data?.length}>
            {days.data?.map((d) => (
              <tr key={d.day}>
                <Td>{d.day}</Td>
                <Td>{d.last_seq}</Td>
                <Td mono>{d.last_hash}</Td>
                <Td>
                  {d.published_url ? (
                    <a href={d.published_url} rel="noopener noreferrer" className="text-primary underline-offset-4 hover:underline">
                      {formatDate(d.published_at, locale)}
                    </a>
                  ) : (
                    <span className="text-muted">{t.journal.pending}</span>
                  )}
                </Td>
              </tr>
            ))}
          </Table>
        </State>
      </Section>
    </Page>
  );
}
