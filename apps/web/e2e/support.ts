// Outils des tests de bout en bout : comptes du back-office écrits par e2e_seed.py et TOTP.
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";

type Account = { email: string; password: string; secret: string };
type AppAccount = { email: string; password: string; token: string };

export function accounts(): Record<"admin" | "viewer", Account> & Record<"app_reset" | "app_delete", AppAccount> {
  const path = process.env.E2E_ACCOUNTS;
  if (!path) throw new Error("E2E_ACCOUNTS : fichier écrit par services/api/scripts/e2e_seed.py");
  return JSON.parse(readFileSync(path, "utf8"));
}

function base32(secret: string): Buffer {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secret.replace(/=+$/, "")) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  const bytes: number[] = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) bytes.push(parseInt(bits.slice(i, i + 8), 2));
  return Buffer.from(bytes);
}

export function totp(secret: string, step: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const h = createHmac("sha1", base32(secret)).update(counter).digest();
  const offset = h[h.length - 1] & 15;
  return String((h.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

const usedSteps = new Map<string, number>();

/** Code neuf : l'anti-rejeu refuse un pas déjà utilisé, on attend le suivant si besoin. */
export async function freshCode(secret: string): Promise<string> {
  for (;;) {
    const step = Math.floor(Date.now() / 30_000);
    if ((usedSteps.get(secret) ?? -1) < step) {
      usedSteps.set(secret, step);
      return totp(secret, step);
    }
    await new Promise((r) => setTimeout(r, 1_000));
  }
}

export function wrongCode(secret: string): string {
  const step = Math.floor(Date.now() / 30_000);
  const valid = new Set([-1, 0, 1].map((d) => totp(secret, step + d)));
  for (let i = 0; ; i++) {
    const candidate = String(i).padStart(6, "0");
    if (!valid.has(candidate)) return candidate;
  }
}

export async function login(page: Page, who: "admin" | "viewer"): Promise<void> {
  const account = accounts()[who];
  await page.goto("/admin/login");
  await page.fill('input[name="email"]', account.email);
  await page.fill('input[name="password"]', account.password);
  await page.fill('input[name="code"]', await freshCode(account.secret));
  await page.getByTestId("login-submit").click();
  await page.getByTestId("admin-identity").waitFor();
}

/** En local seulement : fait défiler la page lentement pour qu'on la voie en entier. */
export async function showPage(page: Page): Promise<void> {
  if (process.env.CI || process.env.E2E_SLOWMO === "0") return;
  for (let i = 0; i < 5; i++) {
    await page.mouse.wheel(0, 500);
    await page.waitForTimeout(600);
  }
  await page.evaluate(() => window.scrollTo(0, 0));
}
