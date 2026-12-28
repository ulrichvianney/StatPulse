// Donner un avis : message obligatoire, capture envoyée seulement après la case d'accord,
// version de l'app jointe, erreurs lisibles, indicateur pendant l'envoi. La galerie et l'API
// sont simulées : aucune image réelle.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import { AccessibilityInfo } from "react-native";
import * as ImagePicker from "expo-image-picker";
import FeedbackScreen from "@/app/feedback";
import { appVersion, discardScreenshot, MAX_SCREENSHOT_BASE64, pickScreenshot, sendFeedback } from "@/lib/feedback";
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
// copie du sélecteur dans le cache de l'app : on note les fichiers supprimés
const mockDeleted: string[] = [];
jest.mock("expo-file-system", () => ({
  File: class {
    mockUri: string;
    constructor(mockPath: string) {
      this.mockUri = mockPath;
    }
    get exists() {
      return true;
    }
    delete() {
      mockDeleted.push(this.mockUri);
    }
  },
}));

const picked = (base64 = "aW1hZ2U=", uri = "file:///capture.jpg") => ({
  canceled: false,
  assets: [{ uri, base64, width: 1080, height: 2400 }],
});
const shot = { uri: "file:///c.jpg", base64: "aW1hZ2U=" };
const attached = { screenshot: shot, consent: true } as const;

function json(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
}

function respond(status: number, body: unknown = {}, headers: Record<string, string> = {}) {
  return jest.spyOn(globalThis, "fetch").mockImplementation(async () => json(status, body, headers));
}

/** Réponses successives du serveur, une par appel. */
function respondInTurn(...responses: Response[]) {
  return jest.spyOn(globalThis, "fetch").mockImplementation(async () => responses.shift() ?? json(500, {}));
}

async function sentBody(spy: jest.SpyInstance): Promise<Record<string, unknown>> {
  const request = spy.mock.calls[0][0] as Request;
  expect(new URL(request.url).pathname).toBe("/v1/me/feedback");
  return JSON.parse(await request.text());
}

afterEach(() => {
  jest.restoreAllMocks();
  // réponses du sélecteur non consommées : jamais reportées sur le test suivant
  jest.mocked(ImagePicker.launchImageLibraryAsync).mockReset();
  mockDeleted.length = 0;
});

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
    launch.mockResolvedValueOnce(picked("a".repeat(MAX_SCREENSHOT_BASE64 + 4), "file:///lourde.jpg") as never);
    expect(await pickScreenshot()).toEqual({ kind: "tooBig" });
    // image refusée : sa copie ne reste pas dans le cache
    expect(mockDeleted).toEqual(["file:///lourde.jpg"]);
    launch.mockResolvedValueOnce({ canceled: false, assets: [{ uri: "file:///vide.jpg", base64: null }] } as never);
    expect(await pickScreenshot()).toEqual({ kind: "failed" });
    expect(mockDeleted).toEqual(["file:///lourde.jpg", "file:///vide.jpg"]);
    launch.mockRejectedValueOnce(new Error("galerie indisponible"));
    expect(await pickScreenshot()).toEqual({ kind: "failed" });
  });

  it("envoie le message, la version et la capture avec l'accord", async () => {
    const spy = respond(201, { id: 1, created_at: "2026-12-27T12:00:00Z", screenshot: true });
    expect(await sendFeedback("  Bravo  ", attached)).toBe("sent");
    expect(await sentBody(spy)).toEqual({
      message: "Bravo",
      app_version: "1.0.0 (12)",
      platform: "ios",
      screenshot: { data: "aW1hZ2U=", consent: true },
    });
  });

  it("distingue les trois limites du serveur (429)", async () => {
    // 10 avis par 24 h : sans Retry-After
    respond(429, { detail: "au plus 10 retours par 24 heures" });
    expect(await sendFeedback("x", null)).toBe("tooMany");
    jest.restoreAllMocks();
    // limite par minute
    respond(429, { detail: "trop de requêtes : réessayer plus tard" }, { "retry-after": "42" });
    expect(await sendFeedback("x", attached)).toBe("slowDown");
    jest.restoreAllMocks();
    // essais avec capture du jour UTC
    respond(429, { detail: "trop de tentatives : réessayer plus tard" }, { "retry-after": "36000" });
    expect(await sendFeedback("x", attached)).toBe("tooManyScreenshots");
  });

  it("traduit les autres refus du serveur", async () => {
    respond(422, { detail: "capture illisible" });
    expect(await sendFeedback("x", attached)).toBe("unreadable");
    jest.restoreAllMocks();
    respond(422, { detail: "capture trop grande" });
    expect(await sendFeedback("x", attached)).toBe("tooBig");
    jest.restoreAllMocks();
    // 422 de validation (détail en liste) : message générique, avec ou sans capture
    const validation = { detail: [{ loc: ["body", "message"], msg: "String should have at most 4000 characters", type: "string_too_long" }] };
    respond(422, validation);
    expect(await sendFeedback("x", attached)).toBe("error");
    expect(await sendFeedback("x", null)).toBe("error");
    jest.restoreAllMocks();
    respond(500, { detail: "erreur" });
    expect(await sendFeedback("x", null)).toBe("error");
    jest.restoreAllMocks();
    jest.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Network request failed"));
    expect(await sendFeedback("x", null)).toBe("network");
  });

  it("jeton refusé : relance l'envoi une seule fois", async () => {
    const created = { id: 4, created_at: "2026-12-27T12:00:00Z", screenshot: false };
    let spy = respondInTurn(json(401, { detail: "jeton expiré" }), json(201, created));
    expect(await sendFeedback("x", null)).toBe("sent");
    expect(spy).toHaveBeenCalledTimes(2);
    jest.restoreAllMocks();
    spy = respondInTurn(json(401, { detail: "jeton expiré" }), json(401, { detail: "jeton expiré" }), json(201, created));
    expect(await sendFeedback("x", null)).toBe("signedOut");
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("supprime la copie du sélecteur ; rien à faire sans image", () => {
    discardScreenshot(shot);
    expect(mockDeleted).toEqual(["file:///c.jpg"]);
    discardScreenshot(null);
    expect(mockDeleted).toHaveLength(1);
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
    expect(screen.getByText("Version de l'app jointe à l'envoi : 1.0.0 (12), iOS.")).toBeTruthy();
    const announce = jest.mocked(AccessibilityInfo.announceForAccessibility);
    announce.mockClear();
    await fireEvent.press(screen.getByTestId("feedback-send"));
    expect(screen.getByTestId("feedback-error").props.children).toBe("Écrivez un message avant d'envoyer.");
    // le même refus, une seconde fois : relu (VoiceOver), pas ignoré parce que le texte est identique
    await fireEvent.press(screen.getByTestId("feedback-send"));
    expect(announce.mock.calls.filter(([m]) => m === "Écrivez un message avant d'envoyer.")).toHaveLength(2);
    expect(spy).not.toHaveBeenCalled();

    await fireEvent.changeText(screen.getByTestId("feedback-message"), "Le score probable manque");
    // nombres selon la langue (« 4 000 »), et une phrase pour les lecteurs d'écran
    const max = new Intl.NumberFormat("fr-FR").format(4000);
    const counter = screen.getByTestId("feedback-counter");
    expect(counter.props.children).toBe(`24 / ${max}`);
    expect(counter.props.accessibilityLabel).toBe(`24 sur ${max} caractères`);
    await fireEvent.press(screen.getByTestId("feedback-send"));
    await waitFor(() => expect(screen.getByTestId("feedback-sent")).toBeTruthy());
    expect((await sentBody(spy)).screenshot).toBeNull();
  });

  it("n'envoie la capture qu'une fois l'accord coché ; une nouvelle image le redemande", async () => {
    const spy = respond(201, { id: 2, created_at: "2026-12-27T12:00:00Z", screenshot: true });
    jest
      .mocked(ImagePicker.launchImageLibraryAsync)
      .mockResolvedValueOnce(picked("aW1hZ2U=", "file:///premiere.jpg") as never)
      .mockResolvedValueOnce(picked() as never);
    await render(<FeedbackScreen />);
    await fireEvent.changeText(screen.getByTestId("feedback-message"), "Voir la capture");
    await fireEvent.press(screen.getByTestId("feedback-attach"));
    await waitFor(() => expect(screen.getByTestId("feedback-preview")).toBeTruthy());

    const consent = screen.getByTestId("feedback-consent");
    expect(consent.props.accessibilityState).toMatchObject({ checked: false });
    await fireEvent.press(screen.getByTestId("feedback-send"));
    expect(screen.getByTestId("feedback-error").props.children).toBe("Cochez l'accord pour envoyer la capture, ou retirez-la.");
    expect(spy).not.toHaveBeenCalled();

    await fireEvent.press(consent);
    expect(screen.getByTestId("feedback-consent").props.accessibilityState).toMatchObject({ checked: true });
    await fireEvent.press(screen.getByTestId("feedback-replace"));
    await waitFor(() => expect(screen.getByTestId("feedback-consent").props.accessibilityState).toMatchObject({ checked: false }));
    // l'image remplacée ne reste pas dans le cache de l'app
    expect(mockDeleted).toEqual(["file:///premiere.jpg"]);
    await fireEvent.press(screen.getByTestId("feedback-consent"));

    await fireEvent.press(screen.getByTestId("feedback-send"));
    await waitFor(() => expect(screen.getByTestId("feedback-sent")).toBeTruthy());
    expect((await sentBody(spy)).screenshot).toEqual({ data: "aW1hZ2U=", consent: true });
    // envoyée : sa copie part aussi
    expect(mockDeleted).toEqual(["file:///premiere.jpg", "file:///capture.jpg"]);
  });

  it("affiche les erreurs du sélecteur : image trop lourde, photos inaccessibles", async () => {
    const launch = jest.mocked(ImagePicker.launchImageLibraryAsync);
    launch.mockResolvedValueOnce(picked("a".repeat(MAX_SCREENSHOT_BASE64 + 4)) as never);
    await render(<FeedbackScreen />);
    await fireEvent.press(screen.getByTestId("feedback-attach"));
    await waitFor(() => expect(screen.getByTestId("feedback-error").props.children).toBe("Cette image est trop lourde : choisissez une capture d'écran."));
    expect(screen.queryByTestId("feedback-preview")).toBeNull();
    launch.mockRejectedValueOnce(new Error("galerie indisponible"));
    await fireEvent.press(screen.getByTestId("feedback-attach"));
    await waitFor(() => expect(screen.getByTestId("feedback-error").props.children).toBe("Les photos n'ont pas pu s'ouvrir. Réessayez."));
  });

  it("quitter l'écran avec une image jointe supprime sa copie", async () => {
    jest.mocked(ImagePicker.launchImageLibraryAsync).mockResolvedValue(picked() as never);
    const view = await render(<FeedbackScreen />);
    await fireEvent.press(screen.getByTestId("feedback-attach"));
    await waitFor(() => expect(screen.getByTestId("feedback-preview")).toBeTruthy());
    expect(mockDeleted).toEqual([]);
    await view.unmount();
    expect(mockDeleted).toEqual(["file:///capture.jpg"]);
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
    expect(mockDeleted).toEqual(["file:///capture.jpg"]);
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
    // pendant l'envoi, le message et la capture ne changent plus
    expect(screen.getByTestId("feedback-message").props.editable).toBe(false);
    expect(screen.getByTestId("feedback-attach").props.accessibilityState).toMatchObject({ disabled: true });
    await waitFor(() => expect(spy).toHaveBeenCalled());
    await act(async () => finish(new Response(JSON.stringify({ detail: "au plus 10 retours par 24 heures" }), { status: 429, headers: { "content-type": "application/json" } })));
    await waitFor(() => expect(screen.getByTestId("feedback-error").props.children).toBe("Vous avez envoyé beaucoup d'avis aujourd'hui : réessayez demain."));
    expect(screen.getByTestId("feedback-message").props.value).toBe("Encore un avis");
    expect(screen.getByTestId("feedback-message").props.editable).toBe(true);
    expect(screen.queryByTestId("feedback-send-busy")).toBeNull();
  });

  it("n'affiche rien tant que la session se charge", async () => {
    useSessionStore.setState({ status: "loading", me: null });
    await render(<FeedbackScreen />);
    expect(screen.queryByText("Connectez-vous (onglet Compte) pour donner un avis.")).toBeNull();
    expect(screen.queryByTestId("feedback-send")).toBeNull();
  });
});
