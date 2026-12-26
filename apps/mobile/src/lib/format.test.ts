import { decimal, localIsoDay, longDay, percent, shortHash, time } from "./format";

describe("formatage", () => {
  it("arrondit les probabilités en pourcentages entiers, à la française ou à l'anglaise", () => {
    expect(percent(0.523, "fr")).toBe("52\u202f%");
    expect(percent(0.523, "en")).toBe("52%");
    expect(percent(0.005, "fr")).toBe("1\u202f%");
    expect(decimal(1.718, "fr")).toBe("1,72");
    expect(decimal(1.718, "en")).toBe("1.72");
  });

  it("affiche l'heure et le jour dans le fuseau demandé (UTC stocké, local affiché)", () => {
    const kickoff = "2025-01-15T19:30:00Z";
    expect(time(kickoff, "fr", "Europe/Paris")).toBe("20:30");
    expect(time(kickoff, "en", "America/New_York")).toBe("14:30");
    expect(longDay(new Date("2024-12-20T12:00:00Z"), "fr", "Europe/Paris")).toBe("Vendredi 20 décembre");
    expect(longDay(new Date("2024-12-20T12:00:00Z"), "en", "Europe/Paris")).toBe("Friday 20 December");
    // 23:30 UTC le 15 = déjà le 16 à Paris
    expect(localIsoDay(new Date("2025-01-15T23:30:00Z"), "Europe/Paris")).toBe("2025-01-16");
    expect(localIsoDay(new Date("2025-01-15T23:30:00Z"), "UTC")).toBe("2025-01-15");
  });

  it("abrège les empreintes du journal", () => {
    expect(shortHash("8f3a0000000000000000c21")).toBe("8f3a…c21");
  });
});
