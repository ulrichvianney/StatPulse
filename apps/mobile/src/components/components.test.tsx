import { act, fireEvent, render, screen } from "@testing-library/react-native";
import type * as ReactNative from "react-native";
import { AccessibilityInfo, Platform } from "react-native";
import { ApiError } from "@/lib/api";
import { isLargeText, STACK_FONT_SCALE } from "@/lib/text-scale";
import { useMetaStore } from "@/stores/meta";
import { Segmented } from "./chips";
import { DemoBanner } from "./demo-banner";
import { LiveText, useAnnounce } from "./live-text";
import { probabilitiesLabel, widthClass } from "./probability-bar";
import { EmptyState, ErrorState, LoadingNote, SkeletonList, SLOW_AFTER_MS } from "./states";
import { TAB_LABEL_MAX_SCALE, TabLabel } from "./tab-label";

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
    const text = screen.getByText(/Démo · données rejouées · 15 janv\. 2025/);
    expect(text.props.numberOfLines).toBeUndefined(); // jamais tronqué, texte agrandi compris
  });
});

describe("onglets segmentés", () => {
  const options = [
    { value: "probabilities", label: "Probabilités" },
    { value: "why", label: "Pourquoi" },
  ];
  // le module lui-même (un `import * as` en serait une copie) ; le préréglage Jest de
  // React Native annonce un texte agrandi (fontScale 2), d'où le réglage explicite
  const rn = jest.requireActual<typeof ReactNative>("react-native");
  let spy: jest.SpyInstance | undefined;
  const dimensions = (fontScale: number) => {
    spy = jest.spyOn(rn, "useWindowDimensions").mockReturnValue({ width: 400, height: 800, scale: 2, fontScale });
  };
  afterEach(() => spy?.mockRestore());

  it("côte à côte : un libellé trop long est réduit sur une ligne, l'onglet actif est annoncé", async () => {
    dimensions(1);
    const select = jest.fn();
    await render(<Segmented options={options} selected="probabilities" onSelect={select} />);
    expect(screen.queryByTestId("segmented-stacked")).toBeNull();
    expect(screen.getByRole("tab", { name: "Probabilités", selected: true })).toBeTruthy();
    const label = screen.getByText("Pourquoi");
    expect(label.props.numberOfLines).toBe(1);
    expect(label.props.adjustsFontSizeToFit).toBe(true);
    await fireEvent.press(screen.getByRole("tab", { name: "Pourquoi", selected: false }));
    expect(select).toHaveBeenCalledWith("why");
  });

  it("texte agrandi : les onglets s'empilent, aucun mot coupé", async () => {
    // palier 1,3 d'Android, transmis en float : 1,2999999523…
    dimensions(Math.fround(STACK_FONT_SCALE));
    await render(<Segmented options={options} selected="why" onSelect={() => undefined} testIDPrefix="auth" />);
    expect(screen.getByTestId("segmented-stacked")).toBeTruthy();
    expect(screen.getByTestId("auth-probabilities")).toBeTruthy();
    expect(screen.getByText("Probabilités").props.numberOfLines).toBeUndefined();
  });

  it("seuil d'empilement : le palier Android en float compte, ×1,15 non", () => {
    expect(Math.fround(STACK_FONT_SCALE)).toBeLessThan(STACK_FONT_SCALE);
    expect(isLargeText(Math.fround(STACK_FONT_SCALE))).toBe(true);
    expect(isLargeText(2)).toBe(true);
    expect(isLargeText(1.15)).toBe(false);
    expect(isLargeText(1)).toBe(false);
  });
});

describe("barre d'onglets", () => {
  it("iOS : taille fixe comme la barre native (loupe du système à l'appui long), une ligne", async () => {
    await render(<TabLabel focused>Classement</TabLabel>);
    const label = screen.getByText("Classement");
    expect(label.props.allowFontScaling).toBe(false);
    expect(label.props.numberOfLines).toBe(1);
  });

  it("Android : le libellé grossit avec le réglage du système, jusqu'à un plafond", async () => {
    const os = jest.replaceProperty(Platform, "OS", "android");
    try {
      await render(<TabLabel focused>Classement</TabLabel>);
      const label = screen.getByText("Classement");
      expect(label.props.allowFontScaling).toBe(true);
      expect(label.props.maxFontSizeMultiplier).toBe(TAB_LABEL_MAX_SCALE);
      expect(label.props.numberOfLines).toBe(1);
    } finally {
      os.restore();
    }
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

describe("annonces aux lecteurs d'écran", () => {
  const announce = jest.spyOn(AccessibilityInfo, "announceForAccessibility").mockImplementation(() => undefined);
  afterEach(() => announce.mockClear());

  function Value({ text }: { text: string | null }) {
    useAnnounce(text, { initial: false });
    return null;
  }

  it("iOS : une erreur ou un message d'état est annoncé à VoiceOver (pas de région live)", async () => {
    expect(Platform.OS).toBe("ios"); // préréglage jest-expo
    await render(<ErrorState error={new TypeError("Network request failed")} onRetry={() => undefined} />);
    expect(announce).toHaveBeenCalledWith("Impossible de joindre le serveur.");
    await render(<LiveText alert>Adresse e-mail invalide.</LiveText>);
    expect(announce).toHaveBeenLastCalledWith("Adresse e-mail invalide.");
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("une valeur réglée est annoncée quand elle change, pas quand elle se charge", async () => {
    const { rerender } = await render(<Value text={null} />);
    await rerender(<Value text="Plafond : aucun" />);
    expect(announce).not.toHaveBeenCalled();
    await rerender(<Value text="Plafond : 1 par jour" />);
    expect(announce).toHaveBeenCalledWith("Plafond : 1 par jour");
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
