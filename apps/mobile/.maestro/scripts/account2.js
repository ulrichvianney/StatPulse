/* global output -- variable fournie par Maestro aux scripts */
// Second compte jetable (restauration sur un autre compte), domaine réservé example.org.
output.email2 = "e2e-b-" + Date.now() + "@example.org";
output.password2 = "Parcours-e2e-" + Math.floor(Math.random() * 1e6);
