// Compte et lecteurs d'écran : un seul arrêt par interrupteur, avertissement des notifications
// lu (et relu au même refus), plafond et pause annoncés après un réglage, jamais à l'ouverture,
// info et erreur de connexion jamais confondues.
import { fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import { AccessibilityInfo } from "react-native";
import { AuthForm, NotificationSettings, ResponsibleGaming } from "@/app/(tabs)/account";
import { api } from "@/lib/api";
import { messages } from "@/lib/messages";
import { enablePush } from "@/lib/notifications";
import { useAppConfig, useNotificationPreferences, useResponsibleGaming } from "@/lib/queries";
import { queryClient } from "@/lib/query";

jest.mock("expo-router", () => ({ Link: ({ children }: { children: React.ReactNode }) => children }));
jest.mock("@/lib/queries", () => ({
  useAppConfig: jest.fn(() => ({ data: undefined })),
  useNotificationPreferences: jest.fn(),
  useResponsibleGaming: jest.fn(),
}));
jest.mock("@/lib/notifications", () => ({ enablePush: jest.fn(), unregisterDevice: jest.fn() }));

const n = messages.fr.account.notifications;
const r = messages.fr.account.responsible;
const loaded = <T,>(data: T) => ({ data, isPending: false, isError: false }) as never;

let announce: jest.SpyInstance;
let put: jest.SpyInstance;
beforeEach(() => {
  announce = jest.spyOn(AccessibilityInfo, "announceForAccessibility").mockImplementation(() => undefined);
  announce.mockClear(); // fonction simulée du préréglage React Native, gardée d'un test à l'autre
  put = jest.spyOn(api, "PUT").mockResolvedValue({ data: {}, response: { status: 200 } } as never);
});
afterEach(() => {
  announce.mockRestore();
  put.mockRestore();
});
afterAll(() => queryClient.clear()); // minuteries de ramassage (24 h) : Jest doit pouvoir sortir

describe("notifications", () => {
  beforeEach(() => {
    jest.mocked(useNotificationPreferences).mockReturnValue(loaded({ followed_updates: false, new_predictions: false }));
    jest.mocked(enablePush).mockResolvedValue("denied");
  });

  it("chaque interrupteur est un seul arrêt : libellé et indication, texte visible masqué", async () => {
    await render(<NotificationSettings />);
    const toggle = screen.getByRole("switch", { name: n.newPredictions });
    expect(toggle.props.accessibilityHint).toBe(n.newPredictionsHint);
    expect(screen.queryByText(n.newPredictionsHint)).toBeNull(); // pas relu par le balayage
    expect(screen.getByText(n.newPredictionsHint, { includeHiddenElements: true })).toBeTruthy();
  });

  it("permission refusée : l'avertissement est lu, et relu au refus suivant", async () => {
    await render(<NotificationSettings />);
    const toggle = screen.getByRole("switch", { name: n.newPredictions });
    await fireEvent(toggle, "valueChange", true);
    expect(await screen.findByRole("alert")).toHaveTextContent(n.denied);
    expect(announce).toHaveBeenCalledTimes(1);
    expect(announce).toHaveBeenCalledWith(n.denied);
    await fireEvent(toggle, "valueChange", true);
    await screen.findByRole("alert");
    expect(announce).toHaveBeenCalledTimes(2);
  });
});

describe("jeu responsable", () => {
  const state = (data: { daily_notification_cap: number; paused: boolean; paused_until: string | null }) =>
    jest.mocked(useResponsibleGaming).mockReturnValue(loaded(data));

  it("plafond puis pause : annoncés après le réglage, pas à l'ouverture", async () => {
    state({ daily_notification_cap: 0, paused: false, paused_until: null });
    const { rerender } = await render(<ResponsibleGaming />);
    expect(announce).not.toHaveBeenCalled();

    await fireEvent.press(screen.getByRole("button", { name: r.increase }));
    expect(put).toHaveBeenCalledWith("/v1/me/responsible-gaming", {
      body: { daily_notification_cap: 1, paused_until: null },
    });
    state({ daily_notification_cap: 1, paused: false, paused_until: null }); // réponse du serveur
    await rerender(<ResponsibleGaming />);
    expect(announce).toHaveBeenLastCalledWith("Notifications par jour, au plus : 1 par jour");

    await fireEvent.press(screen.getByRole("button", { name: r.pauseDay }));
    state({ daily_notification_cap: 1, paused: true, paused_until: "2026-12-28T12:00:00Z" });
    await rerender(<ResponsibleGaming />);
    expect(announce).toHaveBeenLastCalledWith(expect.stringMatching(/^Pause jusqu'au .+ : aucune notification\.$/));
    expect(announce).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId("paused-until").props.accessibilityLiveRegion).toBe("polite");
  });

  it("déjà en pause à l'ouverture : affiché, rien d'annoncé", async () => {
    state({ daily_notification_cap: 3, paused: true, paused_until: "2026-12-28T12:00:00Z" });
    await render(<ResponsibleGaming />);
    expect(screen.getByTestId("paused-until")).toBeTruthy();
    expect(announce).not.toHaveBeenCalled();
  });
});

describe("connexion", () => {
  it("info « lien envoyé » puis échecs de connexion : l'info reste seule et n'est pas relue", async () => {
    const errors = jest.spyOn(console, "error");
    const post = jest.spyOn(api, "POST").mockImplementation((async (path: string) =>
      path === "/v1/auth/password-reset-request"
        ? { response: { status: 202 } }
        : { error: { detail: "invalid credentials" }, response: { status: 401 } }) as never);
    const spoken = (text: string) => announce.mock.calls.filter(([m]) => m === text).length;
    try {
      await render(<AuthForm />);
      await fireEvent.press(screen.getByTestId("auth-login"));
      await fireEvent.changeText(screen.getByTestId("email"), "lecteur@example.com");
      await fireEvent.changeText(screen.getByTestId("password"), "mot-de-passe-faux");
      await fireEvent.press(screen.getByTestId("auth-forgot"));
      await screen.findByTestId("auth-info");
      await fireEvent.press(screen.getByTestId("auth-submit"));
      const error = String((await screen.findByTestId("auth-error")).props.children);
      await fireEvent.press(screen.getByTestId("auth-submit")); // même erreur : relue
      await waitFor(() => expect(spoken(error)).toBe(2));
      expect(screen.getAllByTestId("auth-info")).toHaveLength(1);
      expect(screen.getAllByTestId("auth-error")).toHaveLength(1);
      expect(spoken(messages.fr.account.forgotSent)).toBe(1);
      expect(errors.mock.calls.flat().join(" ")).not.toMatch(/same key/);
    } finally {
      post.mockRestore();
      errors.mockRestore();
    }
  });

  it("pays de lancement CI, SN, CM : seuls proposés, sans saisie libre ; refus du serveur traduit", async () => {
    jest.mocked(useAppConfig).mockReturnValue({ data: { data: { launch_countries: ["CI", "SN", "CM"] } } } as never);
    const post = jest.spyOn(api, "POST").mockResolvedValue({
      error: { detail: { code: "country_not_available", message: "pas encore ouvert", launch_countries: ["CI"] } },
      response: { status: 422 },
    } as never);
    try {
      await render(<AuthForm />);
      expect(screen.getAllByRole("radio")).toHaveLength(3);
      for (const code of ["CI", "SN", "CM"]) expect(screen.getByText(code)).toBeTruthy();
      // lecteurs d'écran : le nom du pays, pas le code épelé
      for (const name of ["Côte d'Ivoire", "Sénégal", "Cameroun"]) expect(screen.getByRole("radio", { name })).toBeTruthy();
      expect(screen.queryByText("FR")).toBeNull();
      expect(screen.queryByLabelText(messages.fr.account.countryOther)).toBeNull();
      await fireEvent.changeText(screen.getByTestId("email"), "lecteur@example.com");
      await fireEvent.changeText(screen.getByTestId("password"), "un-mot-de-passe-long");
      await fireEvent.changeText(screen.getByTestId("birth-date"), "31/12/1990");
      await fireEvent.press(screen.getByTestId("auth-submit")); // « FR » par défaut, hors liste : refusé ici
      expect(await screen.findByTestId("auth-error")).toHaveTextContent(messages.fr.account.errors.countryPick);
      expect(post).not.toHaveBeenCalled();
      await fireEvent.press(screen.getByText("SN"));
      await fireEvent.press(screen.getByTestId("auth-submit"));
      await waitFor(() => expect(screen.getByTestId("auth-error")).toHaveTextContent(messages.fr.account.errors.countryUnavailable));
      expect(post).toHaveBeenCalledWith("/v1/auth/register", { body: expect.objectContaining({ country: "SN" }) });
    } finally {
      post.mockRestore();
      jest.mocked(useAppConfig).mockReturnValue({ data: undefined } as never);
    }
  });

  it("lecteurs d'écran : libellé lu une fois, par le champ ; pas de texte indicatif à la place du libellé", async () => {
    await render(<AuthForm />);
    expect(screen.getByLabelText(messages.fr.account.email)).toBeTruthy();
    // le texte visible existe, mais masqué aux lecteurs d'écran
    expect(screen.queryByText(messages.fr.account.email)).toBeNull();
    expect(screen.getByText(messages.fr.account.email, { includeHiddenElements: true })).toHaveProp("importantForAccessibility", "no");
    expect(screen.getByText(messages.fr.account.email, { includeHiddenElements: true })).toHaveProp("accessibilityElementsHidden", true);
    expect(screen.getByTestId("birth-date")).toHaveProp("accessibilityLabel", messages.fr.account.birthDate);
    expect(screen.getByTestId("birth-date").props.placeholder).toBeUndefined();
  });

  it("sans pays de lancement : liste courante et saisie libre", async () => {
    await render(<AuthForm />);
    expect(screen.getByText("FR")).toBeTruthy();
    expect(screen.getByRole("radio", { name: "FR" })).toBeTruthy(); // pas de nom traduit : le code
    expect(screen.getByLabelText(messages.fr.account.countryOther)).toBeTruthy();
  });
});
