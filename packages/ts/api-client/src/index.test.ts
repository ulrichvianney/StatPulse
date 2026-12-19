import { describe, expect, it } from "vitest";
import { createApiClient } from "./index";

describe("api-client", () => {
  it("appelle GET /health et lit la réponse typée", async () => {
    const fetchMock = async () =>
      new Response(JSON.stringify({ version: "0.0.0", status: "ok", database: "ok" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    const client = createApiClient("http://localhost:8000");
    const { data } = await client.GET("/health", { fetch: fetchMock as typeof fetch });
    expect(data?.database).toBe("ok");
  });
});
