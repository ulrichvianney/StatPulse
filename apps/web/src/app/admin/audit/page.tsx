"use client";
import { useState } from "react";
import { Button, formatDate, Page, Section, State, Table, Td, useLoad, useT } from "@/components/admin/ui";
import { adminApi } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

const brief = (value: unknown) => (value == null ? "∅" : JSON.stringify(value).slice(0, 120));

export default function AdminAuditPage() {
  const t = useT();
  const locale = useAdmin((s) => s.locale);
  const [beforeId, setBeforeId] = useState<number | undefined>(undefined);
  const audit = useLoad(() => adminApi.GET("/v1/admin/audit", { params: { query: { limit: 50, before_id: beforeId } } }), [beforeId]);
  const rows = audit.data ?? [];
  return (
    <Page title={t.audit.title}>
      <Section title={t.audit.title} testId="audit">
        <State load={audit}>
          <Table head={t.audit.head} empty={!rows.length}>
            {rows.map((a) => (
              <tr key={a.id} data-testid={`audit-${a.action}`}>
                <Td>{formatDate(a.at, locale)}</Td>
                <Td>{a.admin_email ?? "–"}</Td>
                <Td>{a.role ?? "–"}</Td>
                <Td mono>{a.action}</Td>
                <Td mono>{a.target_type ? `${a.target_type}:${a.target_id ?? ""}` : "–"}</Td>
                <Td>{a.reason ?? "–"}</Td>
                <Td mono>{a.before || a.after ? `${brief(a.before)} → ${brief(a.after)}` : "–"}</Td>
                <Td mono>{a.ip ?? "–"}</Td>
              </tr>
            ))}
          </Table>
          {rows.length === 50 ? (
            <Button kind="ghost" onClick={() => setBeforeId(rows[rows.length - 1].id)}>
              {t.audit.more}
            </Button>
          ) : null}
        </State>
      </Section>
    </Page>
  );
}
