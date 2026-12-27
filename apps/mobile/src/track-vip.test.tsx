// Track record (deux vues séparées, chiffres affichés tels quels) et écran VIP (sans clé
// RevenueCat : aucun prix, aucun achat proposé).
import { fireEvent, render, screen } from "@testing-library/react-native";
import type * as ReactNative from "react-native";
import TrackRecordScreen, { Calibration } from "@/app/(tabs)/track-record";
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
// le vrai fichier de référence, servi tel quel par l'API (aucun chiffre recopié ici)
const backtest = require("../../../data/reference/backtest_reference.json");
const pct = (x: number) => `${Math.round(x * 100)}[\\s\u00a0\u202f]%`;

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
    const seasons: string[] = backtest.period.seasons;
    expect(screen.getByText(new RegExp(`Backtest ${seasons[0]} à ${seasons[seasons.length - 1]} · .*coupes d'Europe comprises`))).toBeTruthy();
    // périmètre marché : championnats avec prix connu, log loss du marché et du modèle
    const league = backtest.league_matches_with_odds;
    const fr = (x: number) => x.toFixed(4).replace(".", ",");
    const market = screen.getByTestId("market");
    expect(market).toHaveTextContent(new RegExp(`log loss ${fr(league.log_loss["Marché (clôture)"])} contre ${fr(league.log_loss["Combiné B + Elo recalibré"])}`));
    expect(market).toHaveTextContent(new RegExp(`dans ${pct(league.favourite_hit_rate.market_close)} des cas contre ${pct(league.favourite_hit_rate.model_C)}`));
    // log loss sur tous les matchs (coupes comprises), distincte de celle face au marché
    expect(screen.getByTestId("bt-log-loss")).toHaveTextContent(new RegExp(fr(backtest.all_matches.log_loss)));
    expect(screen.getAllByText(/^\d{1,3}([\s\u00a0\u202f]\d{3})* issues$/)).toHaveLength(backtest.all_matches.calibration_bins.length);
  });
});

describe("calibration et texte agrandi", () => {
  // le module lui-même (un `import * as` en serait une copie)
  const rn = jest.requireActual<typeof ReactNative>("react-native");
  let spy: jest.SpyInstance | undefined;
  const fontScale = (scale: number) => {
    spy = jest.spyOn(rn, "useWindowDimensions").mockReturnValue({ width: 400, height: 800, scale: 2, fontScale: scale });
  };
  afterEach(() => spy?.mockRestore());

  it("taille normale : tranche, barre et taux sur une ligne", async () => {
    fontScale(1);
    await render(<Calibration bins={live.calibration} />);
    expect(screen.queryByTestId("calibration-stacked")).toBeNull();
    expect(screen.getByText("4 issues")).toBeTruthy();
  });

  it("texte agrandi : tranche et taux au-dessus de la barre, même lecture d'écran", async () => {
    fontScale(2);
    await render(<Calibration bins={live.calibration} />);
    expect(screen.getAllByTestId("calibration-stacked")).toHaveLength(2);
    expect(screen.getAllByLabelText(/^Tranche 60-70/)[0].props.accessibilityLabel).toBe(
      "Tranche 60-70\u202f% : annoncé 65\u202f%, observé 100\u202f% · 4 issues",
    );
  });
});

describe("track record, ancien format en cache", () => {
  it("affiche une erreur avec Réessayer au lieu de planter", async () => {
    jest.mocked(useTrackRecord).mockReturnValue(ok(live) as never);
    jest.mocked(useLedgerDays).mockReturnValue(ok({ days: [], repository: null }) as never);
    jest.mocked(useBacktest).mockReturnValue(ok({ kind: "backtest", period: "2023-24 à 2025-26" }) as never);
    await render(<TrackRecordScreen />);
    await fireEvent.press(screen.getByRole("tab", { name: "Backtest du prototype" }));
    expect(screen.queryByTestId("track-backtest")).toBeNull();
    expect(screen.getByText("Réessayer")).toBeTruthy();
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
