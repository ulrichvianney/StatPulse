// Le script téléchargeable valide la chaîne démo servie par l'API (jours scellés).
import { spawnSync } from "node:child_process";
import { expect, test } from "@playwright/test";
import { API_URL } from "../playwright.config";

test("verify_ledger.py valide la chaîne démo de bout en bout", async ({ request }) => {
  const download = await request.get("/downloads/verify_ledger.py");
  expect(download.status()).toBe(200);
  const python = process.env.PYTHON ?? (process.platform === "win32" ? "python" : "python3");
  const run = spawnSync(python, ["public/downloads/verify_ledger.py", "--api", `${API_URL}/v1`], { encoding: "utf8" });
  expect(run.status, run.stderr + run.stdout).toBe(0);
  expect(run.stdout).toMatch(/^OK/m);
});
