// Écrans de l'étape 2 : carte de match et fiche. Règle : un contenu VIP n'est jamais affiché
// si l'API ne l'envoie pas (pas de fausse valeur, pas de chiffre deviné).
import { render, screen } from "@testing-library/react-native";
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
}));

const base: FixtureSummary = {
  id: 7,
  kickoff_at: "2025-01-15T19:45:00Z",
  status: "NS",
  competition: { id: 1, api_sports_id: 2, name: "UEFA Champions League", country: null, kind: "cup" },
  home: { id: 1, name: "Arsenal" },
  away: { id: 2, name: "Chelsea" },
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
      { fixture_id: 1, kickoff_at: "2025-01-01T15:00:00Z", opponent: { id: 3, name: "X" }, venue: "home", goals_for: 2, goals_against: 0, result: "W" },
    ],
    absences: [{ player_id: 11, player: "B. Saka", type: "Missing Fixture", reason: "Injury", availability: "observed" }],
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
    expect(screen.getByLabelText("Arsenal 52\u202f%, nul 25\u202f%, Chelsea 23\u202f%")).toBeTruthy();
    expect(screen.getByText("Confiance élevée")).toBeTruthy();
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
    expect(screen.getByText("· Modèle sans tirs cadrés")).toBeTruthy();
    expect(screen.getByText("· Absences estimées")).toBeTruthy();
    expect(screen.getByText(/Analyse finale · confiance moyenne/)).toBeTruthy();
  });
});
