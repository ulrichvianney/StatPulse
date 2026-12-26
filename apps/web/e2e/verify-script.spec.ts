// Le script téléchargeable valide la chaîne démo servie par l'API (jours scellés).
import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { API_URL } from "../playwright.config";

test("verify_ledger.py valide la chaîne démo de bout en bout", async ({ request }) => {
  const download = await request.get("/downloads/verify_ledger.py");
  expect(download.status()).toBe(200);
  const python = process.env.PYTHON ?? (process.platform === "win32" ? "python" : "python3");
  // le fichier réellement servi par le site, exécuté depuis un dossier temporaire
  const script = join(mkdtempSync(join(tmpdir(), "statpulse-verify-")), "verify_ledger.py");
  writeFileSync(script, await download.body());
  const run = spawnSync(python, [script, "--api", `${API_URL}/v1`], { encoding: "utf8" });
  expect(run.status, run.stderr + run.stdout).toBe(0);
  expect(run.stdout).toMatch(/^OK/m);
});
