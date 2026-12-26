// Lectures de l'API publique, côté serveur uniquement. Chaque appel attend une vraie requête
// (`connection()`) : rien n'est appelé au build, et une API injoignable donne `null` (la page
// affiche alors un message, jamais une erreur).
import { createApiClient, type components } from "@statpulse/api-client";
import { connection } from "next/server";

export type Schemas = components["schemas"];

/** URL de l'API côté serveur (variable non secrète). */
export const API_URL = process.env.API_URL ?? "http://localhost:8000";

export const api = createApiClient(API_URL);

type Envelope<T> = { meta: Schemas["Meta"]; data: T };

async function read<T>(call: () => Promise<{ data?: Envelope<T> }>): Promise<Envelope<T> | null> {
  await connection();
  try {
    const { data } = await call();
    return data ?? null;
  } catch {
    return null;
  }
}

export const getCompetitions = () => read(() => api.GET("/v1/competitions"));
export const getTrackRecord = () => read(() => api.GET("/v1/track-record"));
export const getBacktest = () => read(() => api.GET("/v1/track-record/backtest"));
export const getLedgerDays = (limit = 30) => read(() => api.GET("/v1/ledger/days", { params: { query: { limit } } }));
export const getFixtures = (date: string, competition: number) =>
  read(() => api.GET("/v1/fixtures", { params: { query: { date, competition, tz: "UTC", limit: 200 } } }));
