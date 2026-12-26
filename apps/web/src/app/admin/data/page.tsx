"use client";
import { useState } from "react";
import { Button, Feedback, Field, inputClass, Page, Section, State, Table, Td, useCanWrite, useLoad, useT } from "@/components/admin/ui";
import { adminApi, errorText } from "@/lib/admin-api";

type Pending = { id: number; mode: "adopt" | "map" } | null;

export default function AdminDataPage() {
  const t = useT();
  const canWrite = useCanWrite("operator");
  const coverage = useLoad(() => adminApi.GET("/v1/admin/data/coverage"));
  const unmatched = useLoad(() => adminApi.GET("/v1/admin/data/unmatched"));
  const [pending, setPending] = useState<Pending>(null);
  const [key, setKey] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const run = async () => {
    if (!pending) return;
    const path = { entity_id: pending.id };
    const result =
      pending.mode === "adopt"
        ? await adminApi.POST("/v1/admin/data/unmatched/{entity_id}/adopt", { params: { path }, body: { key: key.trim() || null } })
        : await adminApi.POST("/v1/admin/data/unmatched/{entity_id}/map", { params: { path }, body: { team_key: key.trim() } });
    if (result.data) {
      setMessage({ ok: true, text: `${t.common.done} → ${result.data.internal_key}` });
      setPending(null);
      setKey("");
      unmatched.reload();
      coverage.reload();
    } else {
      setMessage({ ok: false, text: errorText(result.error, t.common.error) });
    }
  };

  return (
    <Page title={t.data.title}>
      <Section title={t.data.coverage}>
        <State load={coverage}>
          <Table head={t.data.coverageHead} empty={!coverage.data?.length}>
            {coverage.data?.map((r) => (
              <tr key={`${r.competition}-${r.season}`}>
                <Td>{r.name}</Td>
                <Td>{r.season}</Td>
                <Td>{r.fixtures}</Td>
                <Td>{r.with_result}</Td>
                <Td>{r.with_absences}</Td>
                <Td>{r.with_player_stats}</Td>
                <Td>{r.duplicates}</Td>
                <Td>{r.unmatched}</Td>
                <Td>
                  <span className={r.ok ? "text-positive" : "text-negative"}>{r.ok ? "OK" : "KO"}</span>
                </Td>
              </tr>
            ))}
          </Table>
        </State>
      </Section>
      <Section title={t.data.unmatched} testId="unmatched">
        {!canWrite ? <p className="text-sm text-muted">{t.common.readOnly}</p> : null}
        <Feedback message={message} />
        <State load={unmatched}>
          <Table head={t.data.unmatchedHead} empty={!unmatched.data?.length}>
            {unmatched.data?.map((e) => (
              <tr key={e.id} data-testid={`unmatched-${e.id}`}>
                <Td>{e.id}</Td>
                <Td>{e.entity_type}</Td>
                <Td>{e.name ?? "–"}</Td>
                <Td mono>{e.external_id ?? e.key}</Td>
                <Td mono>{e.context ? JSON.stringify(e.context) : "–"}</Td>
                <Td>{e.occurrences}</Td>
                <Td>
                  {canWrite ? (
                    pending?.id === e.id ? (
                      <div className="grid min-w-64 gap-2">
                        <Field label={pending.mode === "adopt" ? t.data.adoptKey : t.data.mapKey}>
                          <input value={key} onChange={(ev) => setKey(ev.target.value)} className={inputClass} name="team-key" required={pending.mode === "map"} />
                        </Field>
                        <div className="flex gap-2">
                          <Button onClick={run} disabled={pending.mode === "map" && key.trim().length < 3} testId="confirm-resolve">
                            {t.common.confirm}
                          </Button>
                          <Button kind="ghost" onClick={() => setPending(null)}>{t.common.cancel}</Button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex flex-wrap gap-2">
                        <Button kind="ghost" onClick={() => { setPending({ id: e.id, mode: "adopt" }); setKey(""); }} testId={`adopt-${e.id}`}>
                          {t.data.adopt}
                        </Button>
                        <Button kind="ghost" onClick={() => { setPending({ id: e.id, mode: "map" }); setKey(""); }}>
                          {t.data.map}
                        </Button>
                      </div>
                    )
                  ) : (
                    "–"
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
