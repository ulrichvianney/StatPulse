import { act, fireEvent, render, screen } from "@testing-library/react-native";
import { ApiError } from "@/lib/api";
import { useMetaStore } from "@/stores/meta";
import { DemoBanner } from "./demo-banner";
import { probabilitiesLabel, widthClass } from "./probability-bar";
import { EmptyState, ErrorState, LoadingNote, SkeletonList, SLOW_AFTER_MS } from "./states";

describe("bandeau démo", () => {
  afterEach(() => useMetaStore.setState({ mode: null, now: null }));

  it("n'apparaît pas en mode normal", async () => {
    useMetaStore.setState({ mode: "normal", now: "2025-01-15T18:00:00Z" });
    await render(<DemoBanner />);
    expect(screen.queryByTestId("demo-banner")).toBeNull();
  });

  it("apparaît en mode démo avec la date simulée", async () => {
    useMetaStore.setState({ mode: "demo", now: "2025-01-15T18:00:00Z" });
    await render(<DemoBanner />);
    expect(screen.getByTestId("demo-banner")).toBeTruthy();
    expect(screen.getByText(/Démo · données rejouées · 15 janv\. 2025/)).toBeTruthy();
  });
});

describe("états", () => {
  it("chargement : squelettes annoncés aux lecteurs d'écran", async () => {
    await render(<SkeletonList />);
    expect(screen.getByLabelText("Chargement…")).toBeTruthy();
  });

  it("vide : message explicite", async () => {
    await render(<EmptyState message="Pas de match pour ce jour." />);
    expect(screen.getByText("Pas de match pour ce jour.")).toBeTruthy();
  });

  it("erreur réseau ou serveur : message adapté et bouton Réessayer", async () => {
    const retry = jest.fn();
    const { rerender } = await render(<ErrorState error={new TypeError("Network request failed")} onRetry={retry} />);
    expect(screen.getByText("Impossible de joindre le serveur.")).toBeTruthy();
    await fireEvent.press(screen.getByRole("button", { name: "Réessayer" }));
    expect(retry).toHaveBeenCalledTimes(1);
    await rerender(<ErrorState error={new ApiError(503, "indisponible")} onRetry={retry} />);
    expect(screen.getByText("Le serveur n'a pas pu répondre.")).toBeTruthy();
  });
});

describe("barre de probabilités", () => {
  it("se lit « Arsenal 52 %, nul 25 %, Chelsea 23 % »", async () => {
    const label = probabilitiesLabel(
      "{home} {pHome}, nul {pDraw}, {away} {pAway}",
      "Arsenal",
      "Chelsea",
      { home: 0.52, draw: 0.25, away: 0.23 },
      "fr",
    );
    expect(label).toBe("Arsenal 52\u202f%, nul 25\u202f%, Chelsea 23\u202f%");
    expect(widthClass(0.523)).toBe("w-[52%]");
    expect(widthClass(1.2)).toBe("w-[100%]");
  });
});

describe("chargement visible", () => {
  afterEach(() => jest.useRealTimers());

  it("affiche « Chargement… », puis signale un serveur lent", async () => {
    jest.useFakeTimers();
    await render(<LoadingNote />);
    expect(screen.getByText("Chargement…")).toBeTruthy();
    await act(async () => {
      jest.advanceTimersByTime(SLOW_AFTER_MS + 10);
    });
    expect(screen.getByText("Le serveur met du temps à répondre…")).toBeTruthy();
  });

  it("la liste en chargement montre l'indicateur", async () => {
    await render(<SkeletonList />);
    expect(screen.getByTestId("loading")).toBeTruthy();
  });
});
