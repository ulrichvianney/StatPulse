// Écrans de l'étape 2 : carte de match et fiche. Règle : un contenu VIP n'est jamais affiché
// si l'API ne l'envoie pas (pas de fausse valeur, pas de chiffre deviné).
import { fireEvent, render, screen } from "@testing-library/react-native";
import MatchScreen from "@/app/match/[id]";
import { MatchCard } from "@/components/match-card";
import type { FixtureDetail, FixtureSummary, Prediction } from "@/lib/matches";
import { useFixture, usePrediction } from "@/lib/queries";

jest.mock("expo-router", () => ({
  Link: ({ children }: { children: React.ReactNode }) => children,
  router: { back: jest.fn(), canGoBack: () => true, replace: jest.fn() },
  useLocalSearchParams: () => ({ id: "7" }),
}));
jest.mock("@/lib/queries", () => ({
  useFixture: jest.fn(),
  usePrediction: jest.fn(),
  useFollows: () => ({ data: undefined }),
  useAppConfig: () => ({ data: { data: { official_lineups: false, team_logos: false } } }),
}));

const base: FixtureSummary = {
  id: 7,
  kickoff_at: "2025-01-15T19:45:00Z",
  status: "NS",
  competition: { id: 1, api_sports_id: 2, name: "UEFA Champions League", country: null, kind: "cup" },
  home: { id: 1, name: "Arsenal", logo_url: null },
  away: { id: 2, name: "Chelsea", logo_url: null },
  score: null,
  prediction: null,
};
const summary = (extra: Partial<NonNullable<FixtureSummary["prediction"]>>) => ({
  ...base,
  prediction: { status: "final" as const, published_at: "2025-01-14T20:00:00Z", access: "vip" as const, locked: true, ...extra },
});

const detail = (prediction: FixtureSummary["prediction"]): FixtureDetail => ({
  ...base,
  prediction,
  round: null,
  home_detail: {
    form: [
      { fixture_id: 1, kickoff_at: "2025-01-01T15:00:00Z", opponent: { id: 3, name: "X", logo_url: null }, venue: "home", goals_for: 2, goals_against: 0, result: "W" },
    ],
    absences: [
      { player_id: 11, player: "B. Saka", type: "Missing Fixture", reason: "Knee Injury", reason_code: "knee_injury", availability: "observed" },
      // motif inconnu de la table : affiché tel qu'API-Sports l'envoie
      { player_id: 12, player: "J. Test", type: "Questionable", reason: "Synthetic Strain", reason_code: null, availability: "observed" },
    ],
  },
  away_detail: { form: [], absences: [] },
});

const ledger = {
  fixture_id: 7,
  status: "final" as const,
  published_at: "2025-01-14T20:00:00Z",
  as_of: "2025-01-14T20:00:00Z",
  model_version: "C",
  ledger_seq: 12,
  ledger_hash: "8f3a00000000000000000000000000000000000000000000000000000000c21",
  replay: false,
  confidence_rule: "v2",
};

const ok = <T,>(data: T) => ({ isPending: false, isError: false, isRefetching: false, data: { data }, refetch: jest.fn() });

describe("carte de match", () => {
  it("match VIP verrouillé : cadenas, aucun pourcentage", async () => {
    await render(<MatchCard fixture={summary({})} />);
    expect(screen.getByText("Probabilités réservées aux abonnés VIP")).toBeTruthy();
    expect(screen.getByText("VIP")).toBeTruthy();
    expect(screen.queryByText(/%/, { includeHiddenElements: true })).toBeNull();
    expect(screen.getByText(/Ligue des champions · \d\d:\d\d/)).toBeTruthy();
  });

  it("match découverte : badge, probabilités et confiance envoyées par l'API", async () => {
    await render(
      <MatchCard
        fixture={summary({ access: "discovery", locked: false, probabilities: { home: 0.52, draw: 0.25, away: 0.23 }, confidence: "high" })}
      />,
    );
    expect(screen.getByText("Analyse gratuite")).toBeTruthy();
    expect(screen.getByText("Confiance élevée")).toBeTruthy();
    // lecteurs d'écran : la carte se lit d'un seul tenant, la barre n'est pas un arrêt de plus
    const label: string = screen.getByTestId("match-7").props.accessibilityLabel;
    expect(label).toMatch(/^Ligue des champions, \d\d:\d\d\. /);
    expect(label.replace(/^[^.]*\. /, "")).toBe(
      "Analyse gratuite. Arsenal contre Chelsea. Arsenal 52\u202f%, nul 25\u202f%, Chelsea 23\u202f%. Confiance élevée",
    );
    expect(screen.queryByRole("image")).toBeNull();
  });

  it("match terminé : score final lu sans tiret, probabilités réservées au VIP", async () => {
    await render(
      <MatchCard
        fixture={{
          ...summary({ access: "vip", locked: true }),
          status: "FT",
          score: { home: 2, away: 1 },
        }}
      />,
    );
    const label: string = screen.getByTestId("match-7").props.accessibilityLabel;
    expect(label.replace(/^[^.]*\. /, "")).toBe(
      "VIP. Score final : Arsenal 2, Chelsea 1. Probabilités réservées aux abonnés VIP",
    );
  });

  it("sans pronostic : annonce la publication la veille", async () => {
    await render(<MatchCard fixture={base} />);
    expect(screen.getByText("Analyse publiée la veille du match")).toBeTruthy();
  });
});

describe("fiche match", () => {
  jest.setTimeout(30_000); // premier rendu de l'écran complet, lent sous Jest
  it("verrouillée : carte VIP, empreinte publique, aucune valeur du pronostic", async () => {
    jest.mocked(useFixture).mockReturnValue(ok(detail(summary({}).prediction)) as never);
    jest.mocked(usePrediction).mockReturnValue(ok({ ...ledger, access: "vip", locked: true }) as never);
    await render(<MatchScreen />);
    expect(screen.getByTestId("locked-card")).toBeTruthy();
    expect(screen.getByText(/empreinte 8f3a…c21/)).toBeTruthy();
    expect(screen.queryByTestId("most-likely-score")).toBeNull();
    expect(screen.queryByTestId("probabilities")).toBeNull();
    expect(screen.queryByText(/%/, { includeHiddenElements: true })).toBeNull();
    expect(screen.getByText("B. Saka")).toBeTruthy(); // les absences sont publiques
  });

  it("complète (match découverte) : score probable, marchés et qualité des données", async () => {
    const full: Prediction = {
      ...ledger,
      access: "discovery",
      locked: false,
      probabilities: { home: 0.52, draw: 0.25, away: 0.23 },
      confidence: "medium",
      over_25: 0.58,
      btts: 0.61,
      double_chance: { home_or_draw: 0.77, draw_or_away: 0.48, home_or_away: 0.75 },
      most_likely_score: { home: 2, away: 1, probability: 0.11 },
      expected_goals: { home: 1.72, away: 1.18 },
      data_quality: { goal_model: "A", absences_availability_home: "estimated" },
      factors: [{ factor: "home", label_fr: "Force à domicile", label_en: "Home strength", points: 6, players: [] }],
    };
    jest.mocked(useFixture).mockReturnValue(ok(detail(summary({ access: "discovery", locked: false }).prediction)) as never);
    jest.mocked(usePrediction).mockReturnValue(ok(full) as never);
    await render(<MatchScreen />);
    expect(screen.queryByTestId("locked-card")).toBeNull();
    expect(screen.getByTestId("most-likely-score")).toHaveTextContent("2 – 1");
    expect(screen.getByText("58\u202f%")).toBeTruthy();
    expect(screen.getByText("1,72 – 1,18")).toBeTruthy();
    expect(screen.getByLabelText(/^Buts attendus, .+ 1,72, .+ 1,18$/)).toBeTruthy();
    expect(screen.getByText("· Modèle sans tirs cadrés")).toBeTruthy();
    expect(screen.getByText("· Absences estimées")).toBeTruthy();
    expect(screen.getByLabelText("Absences estimées")).toBeTruthy(); // puce muette
    expect(screen.getByText(/Analyse finale · confiance moyenne/)).toBeTruthy();
  });

  it("lecteurs d'écran : chaque information se lit en une phrase, les initiales sont muettes", async () => {
    const full: Prediction = {
      ...ledger,
      access: "discovery",
      locked: false,
      probabilities: { home: 0.52, draw: 0.25, away: 0.23 },
      confidence: "medium",
      most_likely_score: { home: 2, away: 1, probability: 0.11 },
      factors: [
        { factor: "home", label_fr: "Force à domicile", label_en: "Home strength", points: 6, players: [] },
        {
          factor: "absences_away",
          label_fr: "Absences de Chelsea",
          label_en: "Chelsea absences",
          points: -3.5,
          players: [{ player_id: 21, label_fr: "R. James", label_en: "R. James", points: -2 }],
        },
      ],
    };
    jest.mocked(useFixture).mockReturnValue(ok(detail(summary({ access: "discovery", locked: false }).prediction)) as never);
    jest.mocked(usePrediction).mockReturnValue(ok(full) as never);
    await render(<MatchScreen />);
    expect(screen.queryByText("ARS")).toBeNull(); // cachées aux lecteurs d'écran…
    expect(screen.getByText("ARS", { includeHiddenElements: true })).toBeTruthy(); // …mais affichées
    expect(screen.getByLabelText("Arsenal, forme récente : victoire")).toBeTruthy();
    expect(screen.getByLabelText("Score le plus probable : Arsenal 2, Chelsea 1, 11\u202f% de chances")).toBeTruthy();

    await fireEvent.press(screen.getByRole("tab", { name: "Pourquoi" }));
    expect(screen.getByLabelText("Force à domicile, +6 points")).toBeTruthy();
    expect(screen.getByLabelText("Absences de Chelsea, \u22123,5 points. R. James, \u22122 points")).toBeTruthy();

    await fireEvent.press(screen.getByRole("tab", { name: "Absences" }));
    expect(screen.getByLabelText("B. Saka, Absent, Blessure au genou")).toBeTruthy();
    expect(screen.getByText("Absent · Blessure au genou")).toBeTruthy();
    expect(screen.getByLabelText("J. Test, Incertain, Synthetic Strain")).toBeTruthy();
  });
});
