"use client";
import { formatDate, Page, Section, State, Table, Td, useLoad, useT } from "@/components/admin/ui";
import { adminApi } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

export default function AdminModelsPage() {
  const t = useT();
  const locale = useAdmin((s) => s.locale);
  const models = useLoad(() => adminApi.GET("/v1/admin/models"));
  return (
    <Page title={t.models.title} lead={t.models.lead}>
      <Section title={t.models.title}>
        <State load={models}>
          <Table head={t.models.head} empty={!models.data?.length}>
            {models.data?.map((m) => (
              <tr key={m.id}>
                <Td>{m.model_version}</Td>
                <Td mono>{m.config_hash.slice(0, 16)}…</Td>
                <Td mono>{m.code_hash.slice(0, 16)}…</Td>
                <Td>{formatDate(m.created_at, locale)}</Td>
                <Td mono>{m.backtest_metrics ? JSON.stringify(m.backtest_metrics).slice(0, 160) : "–"}</Td>
              </tr>
            ))}
          </Table>
        </State>
      </Section>
    </Page>
  );
}
