"use client";
import { useState, type FormEvent } from "react";
import { Button, Feedback, Field, formatDate, inputClass, Page, ReasonForm, Section, State, Table, Td, useCanWrite, useLoad, useT } from "@/components/admin/ui";
import { adminApi, errorText } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

export default function AdminUsersPage() {
  const t = useT();
  const locale = useAdmin((s) => s.locale);
  const canWrite = useCanWrite("admin");
  const [q, setQ] = useState("");
  const users = useLoad(() => adminApi.GET("/v1/admin/users", { params: { query: { q, limit: 50 } } }), [q]);
  const deletions = useLoad(() => adminApi.GET("/v1/admin/users/deletions"));
  const [pending, setPending] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const search = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setQ(String(new FormData(event.currentTarget).get("q") ?? ""));
  };

  const remove = async (reason: string) => {
    if (!pending) return;
    const { error, response } = await adminApi.DELETE("/v1/admin/users/{user_id}", {
      params: { path: { user_id: pending } },
      body: { reason, confirm_id: confirmId.trim() },
    });
    if (response.status === 204) {
      setMessage({ ok: true, text: t.common.done });
      setPending(null);
      setConfirmId("");
      users.reload();
      deletions.reload();
    } else {
      setMessage({ ok: false, text: errorText(error, t.common.error) });
    }
  };

  return (
    <Page title={t.users.title} lead={t.users.lead}>
      <Section title={t.users.title} testId="users">
        <form onSubmit={search} className="flex flex-wrap items-end gap-3">
          <Field label={t.users.search}>
            <input name="q" className={inputClass} maxLength={320} />
          </Field>
          <Button type="submit">{t.journal.search}</Button>
        </form>
        <Feedback message={message} />
        {pending ? (
          <ReasonForm
            prompt={`${t.users.delete} · ${pending}`}
            submitLabel={t.users.delete}
            onSubmit={remove}
            onCancel={() => setPending(null)}
            extra={
              <Field label={t.users.confirmId}>
                <input value={confirmId} onChange={(e) => setConfirmId(e.target.value)} className={`${inputClass} font-mono text-sm`} name="confirm-id" />
              </Field>
            }
          />
        ) : null}
        <State load={users}>
          <Table head={t.users.head} empty={!users.data?.length}>
            {users.data?.map((u) => (
              <tr key={u.id}>
                <Td mono>{u.id}</Td>
                <Td>{u.email ?? "–"}</Td>
                <Td>{u.country}</Td>
                <Td>{formatDate(u.created_at, locale)}</Td>
                <Td>{u.sign_in.join(", ") || "–"}</Td>
                <Td>{u.vip ? `${t.common.yes}${u.vip_expires_at ? ` (${formatDate(u.vip_expires_at, locale)})` : ""}` : t.common.no}</Td>
                <Td>
                  {canWrite ? (
                    <Button kind="danger" onClick={() => { setPending(u.id); setConfirmId(""); }}>
                      {t.users.delete}
                    </Button>
                  ) : (
                    "–"
                  )}
                </Td>
              </tr>
            ))}
          </Table>
        </State>
      </Section>
      <Section title={t.users.deletions}>
        <State load={deletions}>
          <Table head={t.users.deletionsHead} empty={!deletions.data?.length}>
            {deletions.data?.map((d) => (
              <tr key={d.id}>
                <Td>{d.id}</Td>
                <Td>{d.source === "self" ? t.users.self : t.users.admin}</Td>
                <Td>{formatDate(d.deleted_at, locale)}</Td>
              </tr>
            ))}
          </Table>
        </State>
      </Section>
    </Page>
  );
}
