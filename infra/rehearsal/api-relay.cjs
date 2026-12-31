// Relais HTTP local vers l'API de la répétition (HTTPS par Caddy, autorité locale), pour un
// appareil Android branché au poste : émulateur ou téléphone en USB, qui ne connaît ni le nom
// api.statpulse.localhost ni l'autorité de Caddy. Le client de développement (variante
// development, seule à accepter le HTTP) y pointe par adb reverse :
//
//   node infra/rehearsal/api-relay.cjs            # écoute 127.0.0.1:8096
//   adb reverse tcp:8096 tcp:8096                 # l'appareil joint localhost:8096
//   EXPO_PUBLIC_API_URL=http://localhost:8096     # pour Metro (apps/mobile)
//
// N'écoute que la boucle locale : rien n'est exposé au réseau, sauf exposition volontaire par un
// tunnel (ngrok, docs/exploitation/repetition.md section 9), qui doit alors présenter
// `--host-header=localhost:8096` pour passer le contrôle du Host. Aucun en-tête n'est journalisé
// (jetons des comptes de test). RELAY_PORT, STATPULSE_REHEARSAL_HOME (caddy-root.crt) au besoin.
const fs = require("node:fs");
const http = require("node:http");
const https = require("node:https");
const os = require("node:os");
const path = require("node:path");

const HOST = "api.statpulse.localhost";
const PORT = Number(process.env.RELAY_PORT || 8096);
const HOME = process.env.STATPULSE_REHEARSAL_HOME || path.join(os.homedir(), ".statpulse-rehearsal");
const ca = fs.readFileSync(path.join(HOME, "caddy-root.crt"));

const ALLOWED = new Set([`localhost:${PORT}`, `127.0.0.1:${PORT}`]);

const server = http.createServer((req, res) => {
  // chemin seulement (pas d'URL absolue, qui viserait un autre site de Caddy) et en-tête Host du
  // relais (pas de page web qui l'atteindrait par un autre nom : DNS rebinding)
  if (!req.url.startsWith("/") || !ALLOWED.has(String(req.headers.host))) {
    res.writeHead(400, { "content-type": "text/plain" });
    res.end("requête refusée par le relais");
    return;
  }
  req.on("error", () => res.destroy());
  const upstream = https.request(
    {
      host: "127.0.0.1",
      port: 443,
      servername: HOST, // SNI : certificat de Caddy pour ce nom
      ca,
      method: req.method,
      path: req.url,
      headers: { ...req.headers, host: HOST },
    },
    (answer) => {
      res.writeHead(answer.statusCode || 502, answer.headers);
      answer.pipe(res);
    },
  );
  upstream.on("error", (e) => {
    console.error(`relais : ${req.method} ${req.url.split("?")[0]} : ${e.code || e.message}`);
    if (!res.headersSent) res.writeHead(502, { "content-type": "text/plain" });
    res.end("API de la répétition injoignable");
  });
  req.pipe(upstream);
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`relais http://127.0.0.1:${PORT} -> https://${HOST} (adb reverse tcp:${PORT} tcp:${PORT})`);
});
