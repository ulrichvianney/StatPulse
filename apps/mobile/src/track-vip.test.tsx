// Track record (deux vues séparées, chiffres affichés tels quels) et écran VIP (sans clé
// RevenueCat : aucun prix, aucun achat proposé).
import { fireEvent, render, screen } from "@testing-library/react-native";
import TrackRecordScreen from "@/app/(tabs)/track-record";
import VipScreen from "@/app/vip";
import { useBacktest, useLedgerDays, useTrackRecord } from "@/lib/queries";
import { useMetaStore } from "@/stores/meta";

jest.mock("expo-router", () => ({
  Link: ({ children }: { children: React.ReactNode }) => children,
  router: { back: jest.fn(), canGoBack: () => true, replace: jest.fn() },
}));
jest.mock("@/lib/queries", () => ({
  useTrackRecord: jest.fn(),
  useBacktest: jest.fn(),
  useLedgerDays: jest.fn(),
}));

const ok = <T,>(data: T) => ({ isPending: false, isError: false, isRefetching: false, data: { data }, refetch: jest.fn() });

const live = {
  kind: "live",
  settled: 6,
  min_settled: 200,
  enough_data: false,
  favourite_win_rate: 1,
  log_loss: 0.5905,
  brier: 0.3,
  calibration: [
    { range: [0.6, 0.7], count: 4, mean_predicted: 0.65, observed_rate: 1 },
    { range: [0.2, 0.3], count: 40, mean_predicted: 0.25, observed_rate: 0.27 },
  ],
  by_competition: [],
  replays_excluded: 0,
};
const backtest = {
  kind: "backtest",
  source: "research/prototype-football",
  period: "2023-24 à 2025-26",
  matches: 5256,
  log_loss_1x2: { C: 0.9815 },
  calibration_gap_points: 0.5,
  all_matches: 6089,
  favourite_win_rate: 0.531,
  high_confidence: { threshold: 0.6, matches: 1689, favourite_win_rate: 0.7 },
  calibration: [{ range: [0.5, 0.6], mean_predicted: 0.548, observed_rate: 0.545 }],
  by_competition: [{ api_sports_id: 2, name_fr: "Ligue des champions", name_en: "Champions League", favourite_win_rate: 0.584 }],
  market: { market_favourite_win_rate: 0.547, model_favourite_win_rate: 0.525 },
  note_fr: "Backtest sur des saisons passées.",
  note_en: "Backtest on past seasons.",
};

describe("track record", () => {
  jest.setTimeout(30_000);
  beforeEach(() => {
    jest.mocked(useTrackRecord).mockReturnValue(ok(live) as never);
    jest.mocked(useBacktest).mockReturnValue(ok(backtest) as never);
    jest.mocked(useLedgerDays).mockReturnValue(
      ok({ days: [{ day: "2025-01-14", sealed: true, last_seq: 9, last_hash: "4c9e000000000000000000000000000000000000000000000000000000000a07b", entries: 3, published: null }], repository: null }) as never,
    );
    useMetaStore.setState({ mode: "demo", now: "2025-01-15T12:00:00Z" });
  });

  it("vue réelle : message de volume trop faible, chiffres provisoires", async () => {
    await render(<TrackRecordScreen />);
    expect(screen.getByTestId("track-live")).toBeTruthy();
    expect(screen.getByText(/Pas encore assez de matchs réglés.*6 sur 200/)).toBeTruthy();
    expect(screen.queryByTestId("track-backtest")).toBeNull();
    expect(screen.getByText(/Chaîne de démonstration/)).toBeTruthy();
    expect(screen.getByText(/14\/01\/2025 · 3 lignes · 4c9e…07b/)).toBeTruthy();
    // volume de chaque tranche affiché, tranche trop maigre signalée
    expect(screen.getByText("4 issues")).toBeTruthy();
    expect(screen.getAllByTestId("calibration-low")).toHaveLength(1);
    expect(screen.getByText(/moins de 30 issues/)).toBeTruthy();
  });

  it("vue backtest : marquée comme telle, marché plus précis affiché", async () => {
    await render(<TrackRecordScreen />);
    await fireEvent.press(screen.getByRole("tab", { name: "Backtest du prototype" }));
    expect(screen.getByTestId("track-backtest")).toBeTruthy();
    expect(screen.getByText(/Backtest 2023-24 à 2025-26 · 6[\s\u00a0\u202f]089 matchs/)).toBeTruthy();
    expect(screen.getByText(/le favori du marché l’emporte dans 55[\s\u00a0\u202f]% des cas, le nôtre dans 53/)).toBeTruthy();
  });
});

describe("écran VIP", () => {
  it("sans clé RevenueCat : l'indique, aucun prix ni bouton d'achat", async () => {
    await render(<VipScreen />);
    expect(screen.getByTestId("vip-unavailable")).toBeTruthy();
    expect(screen.queryByText(/Continuer ·/)).toBeNull();
    expect(screen.getByText(/Réservé aux 18 ans et plus/)).toBeTruthy();
    // aucune promesse sur une fonction qui n'existe pas
    expect(screen.queryByText(/remplaçant/)).toBeNull();
    expect(screen.getByText("Conditions d'utilisation")).toBeTruthy();
  });
});
