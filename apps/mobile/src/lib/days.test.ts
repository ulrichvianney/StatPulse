import {
  calendarDayLabel,
  dayChip,
  monthBounds,
  monthCells,
  monthTitle,
  shiftMonth,
  keepAnchor,
  stripAnchor,
  stripDays,
  weekdayInitials,
} from "./days";
import { messages } from "./messages";

const fr = messages.fr;
const en = messages.en;

describe("barre des jours", () => {
  it("sept jours de part et d'autre du jour de référence, passage de mois compris", () => {
    const days = stripDays("2025-12-27");
    expect(days).toHaveLength(15);
    expect(days[0]).toBe("2025-12-20");
    expect(days[7]).toBe("2025-12-27");
    expect(days[14]).toBe("2026-01-03");
  });

  it("reste sur aujourd'hui tant que le jour choisi y figure, sinon se recentre", () => {
    expect(stripAnchor("2025-12-30", "2025-12-27")).toBe("2025-12-27");
    expect(stripAnchor("2025-12-20", "2025-12-27")).toBe("2025-12-27");
    expect(stripAnchor("2026-02-14", "2025-12-27")).toBe("2026-02-14");
  });

  it("garde sa référence tant que le jour choisi y figure, même loin d'aujourd'hui", () => {
    const today = "2025-12-27";
    expect(keepAnchor("2026-02-14", "2026-02-21", today)).toBe("2026-02-14");
    expect(keepAnchor("2026-02-14", "2026-02-07", today)).toBe("2026-02-14");
    expect(keepAnchor("2026-02-14", "2026-02-22", today)).toBe("2026-02-22");
    // sortie de la barre près d'aujourd'hui : retour à la barre d'aujourd'hui
    expect(keepAnchor("2026-02-14", "2025-12-30", today)).toBe(today);
    expect(keepAnchor(today, "2026-01-03", today)).toBe(today);
  });

  it("Hier, Aujourd'hui, Demain, puis le jour abrégé ; phrase complète pour les lecteurs d'écran", () => {
    const today = "2025-12-27";
    expect(dayChip("2025-12-27", today, "fr", fr.matches)).toEqual({
      top: "Aujourd'hui",
      bottom: "27 déc.",
      spoken: "Aujourd'hui, samedi 27 décembre",
    });
    expect(dayChip("2025-12-26", today, "fr", fr.matches).top).toBe("Hier");
    expect(dayChip("2025-12-28", today, "fr", fr.matches).top).toBe("Demain");
    expect(dayChip("2025-12-29", today, "fr", fr.matches)).toEqual({
      top: "Lun.",
      bottom: "29 déc.",
      spoken: "Lundi 29 décembre",
    });
    expect(dayChip("2025-12-29", today, "en", en.matches)).toEqual({
      top: "Mon",
      bottom: "29 Dec",
      spoken: "Monday 29 December",
    });
    expect(dayChip("2025-12-27", today, "en", en.matches).spoken).toBe("Today, Saturday 27 December");
  });
});

describe("calendrier", () => {
  it("mois précédent et suivant, bornes du mois (années bissextiles comprises)", () => {
    expect(shiftMonth("2025-12", 1)).toBe("2026-01");
    expect(shiftMonth("2025-01", -1)).toBe("2024-12");
    expect(monthBounds("2024-02")).toEqual({ from: "2024-02-01", to: "2024-02-29" });
    expect(monthBounds("2025-02")).toEqual({ from: "2025-02-01", to: "2025-02-28" });
  });

  it("semaines du lundi au dimanche, cases vides hors du mois", () => {
    const cells = monthCells("2025-12"); // le 1er décembre 2025 est un lundi
    expect(cells[0]).toBe("2025-12-01");
    expect(cells.filter(Boolean)).toHaveLength(31);
    expect(cells.length % 7).toBe(0);
    const june = monthCells("2025-06"); // le 1er juin 2025 est un dimanche
    expect(june.slice(0, 7)).toEqual([null, null, null, null, null, null, "2025-06-01"]);
  });

  it("titre du mois et initiales des jours dans les deux langues", () => {
    expect(monthTitle("2025-12", "fr")).toBe("Décembre 2025");
    expect(monthTitle("2025-12", "en")).toBe("December 2025");
    expect(weekdayInitials("fr")).toEqual(["L", "M", "M", "J", "V", "S", "D"]);
    expect(weekdayInitials("en")).toEqual(["M", "T", "W", "T", "F", "S", "S"]);
  });

  it("chaque case se lit avec le nombre de matchs du jour", () => {
    const today = "2025-12-20";
    expect(calendarDayLabel("2025-12-27", 12, today, "fr", fr.calendar)).toBe("Samedi 27 décembre, 12 matchs");
    expect(calendarDayLabel("2025-12-27", 1, today, "fr", fr.calendar)).toBe("Samedi 27 décembre, 1 match");
    expect(calendarDayLabel("2025-12-27", 0, today, "fr", fr.calendar)).toBe("Samedi 27 décembre, aucun match");
    expect(calendarDayLabel("2025-12-27", undefined, today, "en", en.calendar)).toBe("Saturday 27 December");
  });

  it("le jour courant se lit « Aujourd'hui », comme dans la barre des jours", () => {
    expect(calendarDayLabel("2025-12-27", 3, "2025-12-27", "fr", fr.calendar)).toBe("Aujourd'hui, samedi 27 décembre, 3 matchs");
    expect(calendarDayLabel("2025-12-27", undefined, "2025-12-27", "en", en.calendar)).toBe("Today, Saturday 27 December");
  });
});
