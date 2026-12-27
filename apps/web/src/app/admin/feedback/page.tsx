"use client";
// Retours envoyés depuis l'app (docs/adr/0017) : du plus récent au plus ancien, capture jointe
// (JPEG réencodé par l'API, jamais mis en cache) seulement si l'utilisateur l'a acceptée.
import { useState } from "react";
import { Button, fill, formatDate, Page, Section, State, Table, Td, useLoad, useT } from "@/components/admin/ui";
import { adminApi } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

const PAGE = 50;

export default function AdminFeedbackPage() {
  const t = useT();
  const f = t.feedback;
  const locale = useAdmin((s) => s.locale);
  const [beforeId, setBeforeId] = useState<number | undefined>(undefined);
  const list = useLoad(() => adminApi.GET("/v1/admin/feedback", { params: { query: { limit: PAGE, before_id: beforeId } } }), [beforeId]);
  const rows = list.data ?? [];
  return (
    <Page title={f.title} lead={f.lead}>
      <Section title={f.title} testId="feedback-list">
        <State load={list}>
          <Table head={f.head} empty={!rows.length}>
            {rows.map((r) => {
              const src = `/admin/api/v1/admin/feedback/${r.id}/screenshot`;
              return (
                <tr key={r.id} data-testid={`feedback-${r.id}`}>
                  <Td>{formatDate(r.created_at, locale)}</Td>
                  <Td>{r.email ?? <span className="font-mono text-xs">{r.user_id}</span>}</Td>
                  <Td>{r.platform === "ios" ? "iOS" : "Android"}</Td>
                  <Td mono>{r.app_version}</Td>
                  <Td>
                    <p className="max-w-md whitespace-pre-wrap break-words">{r.message}</p>
                  </Td>
                  <Td>
                    {r.has_screenshot ? (
                      <a href={src} target="_blank" rel="noopener noreferrer" aria-label={fill(f.open, { id: r.id })} className="inline-block">
                        {/* eslint-disable-next-line @next/next/no-img-element -- image du relais authentifié, jamais mise en cache ni optimisée */}
                        <img src={src} alt={fill(f.screenshot, { id: r.id })} loading="lazy" className="h-32 w-auto rounded-sm border border-border" data-testid={`screenshot-${r.id}`} />
                      </a>
                    ) : (
                      "–"
                    )}
                  </Td>
                </tr>
              );
            })}
          </Table>
          {rows.length === PAGE ? (
            <Button kind="ghost" onClick={() => setBeforeId(rows[rows.length - 1].id)}>
              {f.more}
            </Button>
          ) : null}
        </State>
      </Section>
    </Page>
  );
}
