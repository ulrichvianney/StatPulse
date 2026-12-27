// Donner un avis : message obligatoire, capture envoyée seulement après la case d'accord,
// version de l'app jointe, erreurs lisibles, indicateur pendant l'envoi. La galerie et l'API
// sont simulées : aucune image réelle.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import { AccessibilityInfo } from "react-native";
import * as ImagePicker from "expo-image-picker";
import FeedbackScreen from "@/app/feedback";
import { appVersion, MAX_SCREENSHOT_BASE64, pickScreenshot, sendFeedback } from "@/lib/feedback";
import { useSessionStore } from "@/lib/session";

jest.mock("expo-router", () => ({
  Link: ({ children }: { children: React.ReactNode }) => children,
  router: { back: jest.fn(), canGoBack: () => true, replace: jest.fn() },
}));
jest.mock("expo-application", () => ({ nativeApplicationVersion: "1.0.0", nativeBuildVersion: "12" }));
jest.mock("expo-image-picker", () => ({
  launchImageLibraryAsync: jest.fn(),
  UIImagePickerPreferredAssetRepresentationMode: { Compatible: "compatible" },
}));

const picked = (base64 = "aW1hZ2U=") => ({
  canceled: false,
  assets: [{ uri: "file:///capture.jpg", base64, width: 1080, height: 2400 }],
});

function respond(status: number, body: unknown = {}) {
  return jest.spyOn(globalThis, "fetch").mockImplementation(async () =>
    new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } }),
  );
}

async function sentBody(spy: jest.SpyInstance): Promise<Record<string, unknown>> {
  const request = spy.mock.calls[0][0] as Request;
  expect(new URL(request.url).pathname).toBe("/v1/me/feedback");
  return JSON.parse(await request.text());
}

afterEach(() => jest.restoreAllMocks());

describe("bibliothèque des avis", () => {
  it("joint la version et le build, sans caractère refusé par l'API", () => {
    expect(appVersion()).toBe("1.0.0 (12)");
  });

  it("choisit une image en JPEG, sans EXIF, et refuse une image trop lourde", async () => {
    const launch = jest.mocked(ImagePicker.launchImageLibraryAsync);
    launch.mockResolvedValueOnce(picked() as never);
    expect(await pickScreenshot()).toEqual({ kind: "picked", screenshot: { uri: "file:///capture.jpg", base64: "aW1hZ2U=" } });
    expect(launch).toHaveBeenCalledWith(expect.objectContaining({ base64: true, exif: false, allowsEditing: false, preferredAssetRepresentationMode: "compatible" }));
    launch.mockResolvedValueOnce({ canceled: true, assets: null } as never);
    expect(await pickScreenshot()).toEqual({ kind: "canceled" });
    launch.mockResolvedValueOnce(picked("a".repeat(MAX_SCREENSHOT_BASE64 + 4)) as never);
    expect(await pickScreenshot()).toEqual({ kind: "tooBig" });
    launch.mockRejectedValueOnce(new Error("galerie indisponible"));
    expect(await pickScreenshot()).toEqual({ kind: "failed" });
  });

  it("envoie le message, la version et la capture avec l'accord", async () => {
    const spy = respond(201, { id: 1, created_at: "2026-12-27T12:00:00Z", screenshot: true });
    expect(await sendFeedback("  Bravo  ", { uri: "file:///c.jpg", base64: "aW1hZ2U=" })).toBe("sent");
    expect(await sentBody(spy)).toEqual({
      message: "Bravo",
      app_version: "1.0.0 (12)",
      platform: "ios",
      screenshot: { data: "aW1hZ2U=", consent: true },
    });
  });

  it("traduit les refus du serveur", async () => {
    respond(429, { detail: "au plus 10 retours par 24 heures" });
    expect(await sendFeedback("x", null)).toBe("tooMany");
    jest.restoreAllMocks();
    respond(422, { detail: "capture illisible" });
    expect(await sendFeedback("x", { uri: "u", base64: "b" })).toBe("unreadable");
    jest.restoreAllMocks();
    respond(500, { detail: "erreur" });
    expect(await sendFeedback("x", null)).toBe("error");
    jest.restoreAllMocks();
    jest.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Network request failed"));
    expect(await sendFeedback("x", null)).toBe("network");
  });
});

describe("écran Donner un avis", () => {
  jest.setTimeout(30_000);
  beforeEach(() => useSessionStore.setState({ status: "signed" }));

  it("demande de se connecter sans compte", async () => {
    useSessionStore.setState({ status: "anonymous", me: null });
    await render(<FeedbackScreen />);
    expect(screen.getByText("Connectez-vous (onglet Compte) pour donner un avis.")).toBeTruthy();
    expect(screen.queryByTestId("feedback-send")).toBeNull();
  });

  it("refuse un message vide, puis envoie avec la version de l'app", async () => {
    const spy = respond(201, { id: 1, created_at: "2026-12-27T12:00:00Z", screenshot: false });
    await render(<FeedbackScreen />);
    expect(screen.getByText("Envoyé avec la version de l'app : 1.0.0 (12) (iOS).")).toBeTruthy();
    const announce = jest.mocked(AccessibilityInfo.announceForAccessibility);
    announce.mockClear();
    await fireEvent.press(screen.getByTestId("feedback-send"));
    expect(screen.getByTestId("feedback-error").props.children).toBe("Écrivez un message avant d'envoyer.");
    // le même refus, une seconde fois : relu (VoiceOver), pas ignoré parce que le texte est identique
    await fireEvent.press(screen.getByTestId("feedback-send"));
    expect(announce.mock.calls.filter(([m]) => m === "Écrivez un message avant d'envoyer.")).toHaveLength(2);
    expect(spy).not.toHaveBeenCalled();

    await fireEvent.changeText(screen.getByTestId("feedback-message"), "Le score probable manque");
    expect(screen.getByText("24 / 4000")).toBeTruthy();
    await fireEvent.press(screen.getByTestId("feedback-send"));
    await waitFor(() => expect(screen.getByTestId("feedback-sent")).toBeTruthy());
    expect((await sentBody(spy)).screenshot).toBeNull();
  });

  it("n'envoie la capture qu'une fois l'accord coché ; une nouvelle image le redemande", async () => {
    const spy = respond(201, { id: 2, created_at: "2026-12-27T12:00:00Z", screenshot: true });
    jest.mocked(ImagePicker.launchImageLibraryAsync).mockResolvedValue(picked() as never);
    await render(<FeedbackScreen />);
    await fireEvent.changeText(screen.getByTestId("feedback-message"), "Voir la capture");
    await fireEvent.press(screen.getByTestId("feedback-attach"));
    await waitFor(() => expect(screen.getByTestId("feedback-preview")).toBeTruthy());

    const consent = screen.getByTestId("feedback-consent");
    expect(consent.props.accessibilityState).toEqual({ checked: false });
    await fireEvent.press(screen.getByTestId("feedback-send"));
    expect(screen.getByTestId("feedback-error").props.children).toBe("Cochez l'accord pour envoyer la capture, ou retirez-la.");
    expect(spy).not.toHaveBeenCalled();

    await fireEvent.press(consent);
    expect(screen.getByTestId("feedback-consent").props.accessibilityState).toEqual({ checked: true });
    await fireEvent.press(screen.getByText("Choisir une autre capture"));
    await waitFor(() => expect(screen.getByTestId("feedback-consent").props.accessibilityState).toEqual({ checked: false }));
    await fireEvent.press(screen.getByTestId("feedback-consent"));

    await fireEvent.press(screen.getByTestId("feedback-send"));
    await waitFor(() => expect(screen.getByTestId("feedback-sent")).toBeTruthy());
    expect((await sentBody(spy)).screenshot).toEqual({ data: "aW1hZ2U=", consent: true });
  });

  it("retirer la capture l'enlève de l'envoi", async () => {
    const spy = respond(201, { id: 3, created_at: "2026-12-27T12:00:00Z", screenshot: false });
    jest.mocked(ImagePicker.launchImageLibraryAsync).mockResolvedValue(picked() as never);
    await render(<FeedbackScreen />);
    await fireEvent.changeText(screen.getByTestId("feedback-message"), "Finalement sans image");
    await fireEvent.press(screen.getByTestId("feedback-attach"));
    await waitFor(() => expect(screen.getByTestId("feedback-remove")).toBeTruthy());
    await fireEvent.press(screen.getByTestId("feedback-remove"));
    expect(screen.queryByTestId("feedback-preview")).toBeNull();
    await fireEvent.press(screen.getByTestId("feedback-send"));
    await waitFor(() => expect(screen.getByTestId("feedback-sent")).toBeTruthy());
    expect((await sentBody(spy)).screenshot).toBeNull();
  });

  it("affiche l'indicateur pendant l'envoi, puis l'erreur du serveur en gardant le message", async () => {
    let finish: (r: Response) => void = () => undefined;
    const spy = jest.spyOn(globalThis, "fetch").mockImplementation(() => new Promise<Response>((resolve) => (finish = resolve)));
    await render(<FeedbackScreen />);
    await fireEvent.changeText(screen.getByTestId("feedback-message"), "Encore un avis");
    await fireEvent.press(screen.getByTestId("feedback-send"));
    expect(screen.getByTestId("feedback-send-busy")).toBeTruthy();
    await waitFor(() => expect(spy).toHaveBeenCalled());
    await act(async () => finish(new Response(JSON.stringify({ detail: "au plus 10 retours par 24 heures" }), { status: 429, headers: { "content-type": "application/json" } })));
    await waitFor(() => expect(screen.getByTestId("feedback-error").props.children).toBe("Vous avez envoyé beaucoup d'avis aujourd'hui : réessayez demain."));
    expect(screen.getByTestId("feedback-message").props.value).toBe("Encore un avis");
    expect(screen.queryByTestId("feedback-send-busy")).toBeNull();
  });
});
