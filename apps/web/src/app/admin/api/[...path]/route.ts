// Relais du back-office vers l'API : le navigateur parle au site (même origine, cookie de session
// HttpOnly SameSite=Strict), le serveur du site parle à l'API. Seules les routes /v1/admin/*
// passent ; l'adresse de l'API est lue à l'exécution (docs/adr/0013-back-office.md).
import { createHmac } from "node:crypto";
import { connection, type NextRequest } from "next/server";

const FORWARDED_REQUEST = ["content-type", "cookie", "x-csrf-token", "user-agent", "accept"];
// nosniff et CSP : ceux que l'API pose sur la capture d'un retour (servie telle quelle)
const FORWARDED_RESPONSE = ["content-type", "set-cookie", "retry-after", "cache-control", "x-content-type-options", "content-security-policy"];

async function relay(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  await connection();
  const { path } = await params;
  if (path.length < 3 || path[0] !== "v1" || path[1] !== "admin" || path.some((p) => p === ".." || p.includes("\\"))) {
    return Response.json({ detail: "introuvable" }, { status: 404 });
  }
  const api = (process.env.API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
  const target = `${api}/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`;
  const headers = new Headers();
  for (const name of FORWARDED_REQUEST) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  // Adresse du visiteur : dernier élément de X-Forwarded-For, celui ajouté par le proxy de tête
  // (Caddy remplace l'en-tête envoyé par le client). Elle est signée pour l'API (HMAC avec
  // ADMIN_RELAY_SECRET) ; l'en-tête du client n'est jamais recopié. Le site ne doit être
  // joignable que par Caddy (docs/adr/0013-back-office.md).
  const ip = request.headers.get("x-forwarded-for")?.split(",").at(-1)?.trim();
  const secret = process.env.ADMIN_RELAY_SECRET ?? "";
  if (ip && secret.length >= 32) {
    headers.set("x-admin-client-ip", ip);
    headers.set("x-admin-relay-signature", createHmac("sha256", secret).update(`statpulse:admin-relay:${ip}`).digest("hex"));
  }
  const method = request.method;
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method,
      headers,
      body: method === "GET" || method === "HEAD" ? undefined : await request.text(),
      redirect: "manual",
      cache: "no-store",
    });
  } catch {
    return Response.json({ detail: "API injoignable" }, { status: 502 });
  }
  const out = new Headers({ "cache-control": "no-store", "x-robots-tag": "noindex, nofollow" });
  for (const name of FORWARDED_RESPONSE) {
    if (name === "set-cookie") {
      for (const cookie of upstream.headers.getSetCookie()) out.append("set-cookie", cookie);
    } else {
      const value = upstream.headers.get(name);
      if (value) out.set(name, value);
    }
  }
  return new Response(upstream.status === 204 ? null : await upstream.arrayBuffer(), { status: upstream.status, headers: out });
}

export { relay as DELETE, relay as GET, relay as POST, relay as PUT };
