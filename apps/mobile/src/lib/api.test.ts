// Middleware du client API : jeton, renouvellement unique sur 401, jamais sur /v1/auth/*.
/* eslint-disable @typescript-eslint/no-require-imports -- modules rechargés après le mock de fetch */
type Api = typeof import("./api") & { meta: typeof import("@/stores/meta").useMetaStore };

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

function load(fetchImpl: (req: Request) => Promise<Response>): Api {
  const fetchMock = jest.fn((input: RequestInfo | URL, init?: RequestInit) =>
    fetchImpl(input instanceof Request ? input : new Request(String(input), init)),
  );
  globalThis.fetch = fetchMock as unknown as typeof fetch;
  let mod!: Api;
  jest.isolateModules(() => {
    mod = { ...require("./api"), meta: require("@/stores/meta").useMetaStore };
  });
  return mod;
}

describe("client API", () => {
  it("n'envoie pas de jeton aux routes d'authentification et ne s'y renouvelle jamais", async () => {
    const seen: (string | null)[] = [];
    const api = load(async (req) => {
      seen.push(req.headers.get("Authorization"));
      return json(401, { detail: "jeton révoqué" });
    });
    const refresh = jest.fn(async () => "neuf");
    api.setTokenSource({ access: async () => "ancien", refresh });
    const { response } = await api.api.POST("/v1/auth/refresh", { body: { refresh_token: "r" } });
    expect(response.status).toBe(401);
    expect(seen).toEqual([null]);
    expect(refresh).not.toHaveBeenCalled();
  });

  it("plusieurs 401 simultanés : un seul renouvellement, lectures rejouées", async () => {
    let current = "ancien";
    const api = load(async (req) => {
      const auth = req.headers.get("Authorization");
      if (auth === "Bearer neuf") return json(200, { meta: { mode: "demo", now: "2025-01-15T12:00:00Z" }, data: [] });
      return json(401, { detail: "expiré" });
    });
    const refresh = jest.fn(async () => {
      await new Promise((r) => setTimeout(r, 10));
      current = "neuf";
      return current;
    });
    api.setTokenSource({ access: async () => current, refresh });
    const results = await Promise.all([
      api.api.GET("/v1/competitions"),
      api.api.GET("/v1/track-record"),
      api.api.GET("/v1/track-record/backtest"),
    ]);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(results.map((r) => r.response.status)).toEqual([200, 200, 200]);
    // la réponse rejouée met aussi à jour le mode et l'heure de l'app
    expect(api.meta.getState().mode).toBe("demo");
  });

  it("une écriture n'est pas rejouée (son corps est consommé)", async () => {
    let calls = 0;
    const api = load(async () => {
      calls += 1;
      return json(401, { detail: "expiré" });
    });
    api.setTokenSource({ access: async () => "ancien", refresh: async () => "neuf" });
    const { response } = await api.api.PUT("/v1/me/notifications", {
      body: { followed_updates: true, new_predictions: false },
    });
    expect(response.status).toBe(401);
    expect(calls).toBe(1);
  });

  it("accepte une réponse native qui n'est pas une instance du Response global (fetch d'Expo)", async () => {
    const api = load(async () => {
      const real = json(200, { meta: { mode: "normal", now: "2026-12-26T12:00:00Z" }, data: [] });
      // objet « réponse » d'un autre type, comme celui du fetch natif d'Expo
      return {
        ok: real.ok,
        status: real.status,
        statusText: real.statusText,
        headers: real.headers,
        clone: () => real.clone(),
        json: () => real.json(),
        text: () => real.text(),
        body: real.body,
      } as unknown as Response;
    });
    const { data, error, response } = await api.api.GET("/v1/competitions");
    expect(error).toBeUndefined();
    expect(response.status).toBe(200);
    expect(data).toEqual({ meta: { mode: "normal", now: "2026-12-26T12:00:00Z" }, data: [] });
  });

  it("attend le jeton fourni de façon asynchrone avant d'envoyer une écriture", async () => {
    const seen: (string | null)[] = [];
    const api = load(async (req) => {
      seen.push(req.headers.get("Authorization"));
      return json(200, { followed_updates: true, new_predictions: false });
    });
    api.setTokenSource({
      access: () => new Promise((r) => setTimeout(() => r("renouvelé"), 10)),
      refresh: async () => null,
    });
    await api.api.PUT("/v1/me/notifications", { body: { followed_updates: true, new_predictions: false } });
    expect(seen).toEqual(["Bearer renouvelé"]);
  });

  it("abandonne une requête sans réponse après le délai", async () => {
    jest.useFakeTimers();
    try {
      const api = load(
        (req) =>
          new Promise<Response>((_, reject) => {
            req.signal.addEventListener("abort", () => reject(new Error("aborted")));
          }),
      );
      // attente posée avant d'avancer l'horloge : le rejet n'est jamais « non géré »
      const rejected = expect(api.api.GET("/v1/competitions")).rejects.toThrow("aborted");
      await jest.advanceTimersByTimeAsync(api.REQUEST_TIMEOUT_MS + 10);
      await rejected;
    } finally {
      jest.useRealTimers();
    }
  });

  it("conserve le corps d'une écriture recopiée pour le délai", async () => {
    let body = "";
    const api = load(async (req) => {
      body = await req.text();
      return json(200, { followed_updates: true, new_predictions: false });
    });
    await api.api.PUT("/v1/me/notifications", { body: { followed_updates: true, new_predictions: false } });
    expect(JSON.parse(body)).toEqual({ followed_updates: true, new_predictions: false });
  });

  it("délai par type : lecture, écriture, renouvellement du jeton", () => {
    const api = load(async () => json(200, {}));
    const req = (path: string, method = "GET") => new Request(`http://api.test${path}`, { method });
    expect(api.timeoutFor(req("/v1/fixtures"))).toBe(api.REQUEST_TIMEOUT_MS);
    expect(api.timeoutFor(req("/v1/me/notifications", "PUT"))).toBe(api.WRITE_TIMEOUT_MS);
    expect(api.timeoutFor(req("/v1/auth/refresh", "POST"))).toBe(api.REFRESH_TIMEOUT_MS);
  });

  it("le GET rejoué après un 401 est lui aussi borné par le délai", async () => {
    jest.useFakeTimers();
    try {
      const api = load(
        (req) =>
          new Promise<Response>((resolve, reject) => {
            if (req.headers.get("Authorization") === "Bearer ancien") return resolve(json(401, { detail: "expiré" }));
            req.signal.addEventListener("abort", () => reject(new Error("aborted")));
          }),
      );
      api.setTokenSource({ access: async () => "ancien", refresh: async () => "neuf" });
      const rejected = expect(api.api.GET("/v1/competitions")).rejects.toThrow("aborted");
      await jest.advanceTimersByTimeAsync(api.REQUEST_TIMEOUT_MS + 10);
      await rejected;
    } finally {
      jest.useRealTimers();
    }
  });
});
