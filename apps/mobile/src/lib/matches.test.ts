import {
  absenceReason,
  competitionName,
  competitionsOf,
  dayOffset,
  qualityNotes,
  shiftDay,
  signedPoints,
  spokenPoints,
  teamCode,
  type FixtureSummary,
} from "./matches";
import { messages } from "./messages";

const q = messages.fr.match.quality;

describe("matches", () => {
  it("décale les jours sans dépendre du fuseau, y compris aux changements de mois", () => {
    expect(shiftDay("2025-01-31", 1)).toBe("2025-02-01");
    expect(shiftDay("2025-03-01", -1)).toBe("2025-02-28");
    expect(dayOffset("2025-01-14", "2025-01-15")).toBe(-1);
  });

  it("traduit les noms de compétitions connus et garde les autres", () => {
    expect(competitionName("UEFA Champions League", "fr")).toBe("Ligue des champions");
    expect(competitionName("UEFA Europa League", "en")).toBe("Europa League");
    expect(competitionName("Serie A", "fr")).toBe("Serie A");
  });

  it("liste les compétitions présentes une seule fois", () => {
    const f = (id: number, name: string) => ({ competition: { id, name } }) as FixtureSummary;
    expect(competitionsOf([f(2, "B"), f(1, "A"), f(2, "B")])).toEqual([
      { id: 2, name: "B" },
      { id: 1, name: "A" },
    ]);
  });

  it("rend la qualité des données lisible", () => {
    expect(qualityNotes(null, q)).toEqual([]);
    expect(qualityNotes({ goal_model: "B", absences_known_home: true, absences_known_away: true }, q)).toEqual([]);
    expect(
      qualityNotes(
        { goal_model: "A", absences_availability_away: "estimated", confidence_caps: ["fallback_model_A", "short_history"] },
        q,
      ),
    ).toEqual([q.goalModelA, q.absencesEstimated, q.shortHistory]);
    expect(qualityNotes({ absences_known_home: false, lineups_known: false }, q)).toEqual([
      q.absencesUnknown,
      q.lineupsUnknown,
    ]);
  });

  it("formate les points et les codes d'équipe", () => {
    expect(signedPoints(6.04, "fr")).toBe("+6");
    expect(signedPoints(-3.5, "fr")).toBe("\u22123,5");
    expect(signedPoints(0, "en")).toBe("0");
    expect(teamCode("Atlético Madrid")).toBe("ATL");
  });

  it("points lus : singulier sous 2 en français, pour 1 seulement en anglais", () => {
    const fr = messages.fr.match;
    const en = messages.en.match;
    expect(spokenPoints(-0.4, "fr", fr)).toBe("\u22120,4 point");
    expect(spokenPoints(1, "fr", fr)).toBe("+1 point");
    expect(spokenPoints(1.96, "fr", fr)).toBe("+2 points"); // arrondi au dixième d'abord
    expect(spokenPoints(-3.5, "fr", fr)).toBe("\u22123,5 points");
    expect(spokenPoints(1, "en", en)).toBe("+1 point");
    expect(spokenPoints(0.4, "en", en)).toBe("+0.4 points");
    expect(spokenPoints(-1, "en", en)).toBe("\u22121 point");
    expect(spokenPoints(0, "fr", fr)).toBe("0 point");
    expect(spokenPoints(-0.04, "en", en)).toBe("0 points");
  });
});

describe("absenceReason", () => {
  it("traduit un motif connu dans la langue de l'app", () => {
    const knee = { reason: "Knee Injury", reason_code: "knee_injury" } as const;
    expect(absenceReason(knee, messages.fr)).toBe("Blessure au genou");
    expect(absenceReason(knee, messages.en)).toBe("Knee injury");
  });

  it("garde le texte d'origine d'un motif inconnu, et rien sans motif", () => {
    expect(absenceReason({ reason: "Synthetic Strain", reason_code: null }, messages.fr)).toBe("Synthetic Strain");
    expect(absenceReason({ reason: "Synthetic Strain" }, messages.fr)).toBe("Synthetic Strain"); // cache d'avant le code
    expect(absenceReason({ reason: null, reason_code: null }, messages.fr)).toBeNull();
    // code ajouté au serveur après cette version de l'app
    const newer = { reason: "Synthetic Strain", reason_code: "synthetic_strain" } as unknown as Parameters<typeof absenceReason>[0];
    expect(absenceReason(newer, messages.fr)).toBe("Synthetic Strain");
  });

  it("traduit chaque code dans les deux langues", () => {
    const codes = Object.keys(messages.fr.match.absenceReason);
    expect(Object.keys(messages.en.match.absenceReason)).toEqual(codes);
    for (const locale of ["fr", "en"] as const) {
      for (const label of Object.values(messages[locale].match.absenceReason)) expect(label.trim()).not.toBe("");
    }
  });
});
