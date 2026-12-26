// Session : renouvellement en vol pendant une déconnexion, jeton attendu avant une requête.
import * as SecureStore from "expo-secure-store";
import { api, refreshOnce } from "./api";
import { queryClient } from "./query";
import { __resetSession, signIn, signOut, useSessionStore } from "./session";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

const ME = { id: "u1", email: "a@example.org", vip: false, entitlements: [], providers: ["email"] };
const tokens = (access: string, refresh: string) => ({
  access_token: access,
  refresh_token: refresh,
  token_type: "bearer" as const,
  expires_in: 900,
});

describe("session", () => {
  let release: (() => void) | null = null;
  const seen: { path: string; auth: string | null }[] = [];

  beforeEach(() => {
    seen.length = 0;
    __resetSession();
    globalThis.fetch = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const req = input instanceof Request ? input : new Request(String(input), init);
      const path = new URL(req.url).pathname;
      seen.push({ path, auth: req.headers.get("Authorization") });
      if (path === "/v1/auth/refresh") {
        await new Promise<void>((r) => (release = r));
        return json(200, tokens("acces-tardif", "refresh-tardif"));
      }
      if (path === "/v1/auth/logout") return new Response(null, { status: 204 });
      if (path === "/v1/me") return json(200, ME);
      return json(200, { meta: { mode: "normal", now: "2026-12-26T12:00:00Z" }, data: [] });
    }) as unknown as typeof fetch;
  });

  afterAll(() => queryClient.clear());

  it("un renouvellement terminé après la déconnexion ne réécrit pas de jeton", async () => {
    await signIn(tokens("acces", "refresh-1"));
    expect(useSessionStore.getState().status).toBe("signed");
    const pending = refreshOnce();
    await new Promise((r) => setTimeout(r, 0));
    await signOut();
    release?.();
    expect(await pending).toBeNull();
    expect(await SecureStore.getItemAsync("statpulse.refresh_token")).toBeNull();
    expect(useSessionStore.getState().status).toBe("anonymous");
    // lecteur anonyme : aucune requête ne porte de jeton
    seen.length = 0;
    await api.GET("/v1/competitions");
    expect(seen).toEqual([{ path: "/v1/competitions", auth: null }]);
  });

  it("connexion depuis l'état anonyme : la relecture du compte porte le nouveau jeton", async () => {
    useSessionStore.setState({ status: "anonymous", me: null });
    await signIn(tokens("acces-neuf", "refresh-neuf"));
    expect(seen).toEqual([{ path: "/v1/me", auth: "Bearer acces-neuf" }]);
    expect(useSessionStore.getState()).toMatchObject({ status: "signed", me: ME });
  });
});
