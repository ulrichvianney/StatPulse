// Lectures de l'API publique, côté serveur uniquement. Chaque appel attend une vraie requête
// (`connection()`) : rien n'est appelé au build, et une API injoignable donne `null` (la page
// affiche alors un message, jamais une erreur).
//
// Cache mémoire court par adresse : le site appelle l'API depuis une seule IP, soumise à la
// limite de débit de l'API. Le nombre d'appels dépend ainsi du nombre d'adresses distinctes par
// minute, pas du trafic du site (les matchs sont lus par jour, toutes compétitions ensemble).
import "server-only";
import { createApiClient, type components } from "@statpulse/api-client";
import { connection } from "next/server";

export type Schemas = components["schemas"];

/** URL de l'API côté serveur (variable non secrète). */
const API_URL = process.env.API_URL ?? "http://localhost:8000";

const api = createApiClient(API_URL);

type Envelope<T> = { meta: Schemas["Meta"]; data: T };

const SHORT = 60_000;
const LONG = 3_600_000;
const MAX_ENTRIES = 500;
const memo = new Map<string, { expires: number; value: Promise<unknown> }>();

async function read<T>(
  key: string,
  ttl: number,
  call: () => Promise<{ data?: Envelope<T> }>,
): Promise<Envelope<T> | null> {
  await connection();
  const now = Date.now();
  const hit = memo.get(key);
  if (hit && hit.expires > now) return hit.value as Promise<Envelope<T> | null>;
  const value = call()
    .then(({ data }) => data ?? null)
    .catch(() => null)
    .then((data) => {
      if (data === null) memo.delete(key); // une erreur n'est jamais gardée
      return data;
    });
  if (memo.size >= MAX_ENTRIES) {
    for (const [k, v] of memo) if (v.expires <= now) memo.delete(k);
    if (memo.size >= MAX_ENTRIES) memo.clear();
  }
  memo.set(key, { expires: now + ttl, value });
  return value;
}

export const getCompetitions = () => read("competitions", SHORT, () => api.GET("/v1/competitions"));
export const getTrackRecord = () => read("track-record", SHORT, () => api.GET("/v1/track-record"));
export const getBacktest = () => read("backtest", LONG, () => api.GET("/v1/track-record/backtest"));
export const getLedgerDays = (limit = 30) =>
  read(`ledger-days:${limit}`, SHORT, () => api.GET("/v1/ledger/days", { params: { query: { limit } } }));
/** Matchs d'un jour UTC, toutes compétitions (filtrées ensuite par la page). */
export const getFixtures = (date: string) =>
  read(`fixtures:${date}`, SHORT, () => api.GET("/v1/fixtures", { params: { query: { date, tz: "UTC", limit: 200 } } }));
