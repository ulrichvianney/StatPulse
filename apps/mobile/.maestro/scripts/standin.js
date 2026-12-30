/* global http, STANDIN, ACTION, OUTCOME -- fournis par Maestro (runScript, env) */
// Pilote le faux RevenueCat (tools/rehearsal-standins, service revenuecat) vu depuis le poste :
// ACTION = reset | next (avec OUTCOME) | cancel | expire | renew...
const body = ACTION === "next" ? JSON.stringify({ outcome: OUTCOME }) : "{}";
const response = http.post(STANDIN + "/__standin/" + ACTION, {
  headers: { "Content-Type": "application/json" },
  body: body,
});
if (response.status !== 200) {
  throw new Error("faux RevenueCat : " + ACTION + " -> HTTP " + response.status + " " + response.body);
}
