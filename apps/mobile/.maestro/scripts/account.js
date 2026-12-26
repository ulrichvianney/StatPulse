/* global output -- variable fournie par Maestro aux scripts */
// Compte jetable pour le parcours d'inscription (domaine réservé example.org, jamais de vraie adresse).
output.email = "e2e-" + Date.now() + "@example.org";
output.password = "Parcours-e2e-" + Math.floor(Math.random() * 1e6);
