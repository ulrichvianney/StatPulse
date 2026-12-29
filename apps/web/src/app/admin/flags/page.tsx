"use client";
import { useState } from "react";
import { Feedback, Field, formatDate, inputClass, Page, ReasonForm, Section, State, Table, Td, useCanWrite, useLoad, useT } from "@/components/admin/ui";
import { adminApi, errorText } from "@/lib/admin-api";
import { useAdmin } from "@/stores/admin";

const VALUE_BETS = "value_bets_enabled";
type Platform = "*" | "ios" | "android" | "web";

export default function AdminFlagsPage() {
  const t = useT();
  const locale = useAdmin((s) => s.locale);
  const canWrite = useCanWrite("admin");
  const flags = useLoad(() => adminApi.GET("/v1/admin/flags"));
  // LAUNCH_COUNTRIES : si la liste est définie, un drapeau ne vise que « * » ou l'un de ces pays
  const launch = useLoad(() => adminApi.GET("/v1/admin/launch-countries")).data ?? [];
  const keys = [...new Set(flags.data?.map((f) => f.key) ?? [])];
  const [key, setKey] = useState("");
  const [typed, setCountry] = useState("*");
  // pays saisi avant l'arrivée de la liste, absent des choix : « * »
  const country = launch.length && !["*", ...launch].includes(typed.trim().toUpperCase()) ? "*" : typed;
  const [platform, setPlatform] = useState<Platform>("*");
  const [enabled, setEnabled] = useState(false);
  const [confirm, setConfirm] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const chosen = key || keys[0] || "";
  const risky = chosen === VALUE_BETS && enabled;

  const save = async (reason: string) => {
    const { data, error } = await adminApi.PUT("/v1/admin/flags", {
      body: { key: chosen, country: country.trim().toUpperCase() || "*", platform, enabled, reason, confirm: risky ? confirm.trim() : null },
    });
    if (data) {
      setMessage({ ok: true, text: t.common.done });
      setConfirm("");
      flags.reload();
    } else {
      setMessage({ ok: false, text: errorText(error, t.common.error) });
    }
  };

  return (
    <Page title={t.flags.title}>
      <Section title={t.flags.title} testId="flags">
        <State load={flags}>
          <Table head={t.flags.head} empty={!flags.data?.length}>
            {flags.data?.map((f) => (
              <tr key={`${f.key}|${f.country}|${f.platform}`} data-testid={`flag-${f.key}-${f.country}-${f.platform}`}>
                <Td mono>{f.key}</Td>
                <Td>{f.country}</Td>
                <Td>{f.platform}</Td>
                <Td>
                  <span className={f.enabled ? "text-positive" : "text-muted"}>{f.enabled ? t.common.yes : t.common.no}</span>
                </Td>
                <Td>{formatDate(f.updated_at, locale)}</Td>
              </tr>
            ))}
          </Table>
        </State>
      </Section>
      <Section title={t.flags.edit}>
        {!canWrite ? (
          <p className="text-sm text-muted">{t.common.readOnly}</p>
        ) : (
          <div className="grid gap-3">
            <div className="grid gap-3 sm:grid-cols-4">
              <Field label={t.flags.key}>
                <select value={chosen} onChange={(e) => setKey(e.target.value)} className={inputClass} name="flag-key">
                  {keys.map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </Field>
              <Field label={t.flags.country}>
                {launch.length ? (
                  <select value={country} onChange={(e) => setCountry(e.target.value)} className={inputClass} name="flag-country">
                    {["*", ...launch].map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input value={country} onChange={(e) => setCountry(e.target.value)} maxLength={2} className={inputClass} name="flag-country" />
                )}
              </Field>
              <Field label={t.flags.platform}>
                <select value={platform} onChange={(e) => setPlatform(e.target.value as Platform)} className={inputClass} name="flag-platform">
                  {["*", "ios", "android", "web"].map((p) => (
                    <option key={p}>{p}</option>
                  ))}
                </select>
              </Field>
              <label className="flex items-center gap-2 self-end pb-2 text-sm text-soft">
                <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} name="flag-enabled" className="size-4 accent-primary" />
                {t.flags.enabled}
              </label>
            </div>
            <Feedback message={message} />
            <ReasonForm
              prompt={`${chosen} · ${country || "*"} · ${platform} → ${enabled ? t.common.yes : t.common.no}`}
              submitLabel={t.common.save}
              onSubmit={save}
              onCancel={() => setMessage(null)}
              extra={
                risky ? (
                  <div className="grid gap-2 rounded-sm border border-negative bg-negative-bg p-3">
                    <p className="text-sm text-negative">{t.flags.valueBets}</p>
                    <Field label={t.flags.confirmKey}>
                      <input value={confirm} onChange={(e) => setConfirm(e.target.value)} className={inputClass} name="flag-confirm" />
                    </Field>
                  </div>
                ) : null
              }
            />
          </div>
        )}
      </Section>
    </Page>
  );
}
