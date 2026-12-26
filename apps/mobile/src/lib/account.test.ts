import * as SecureStore from "expo-secure-store";
import { useViewerStore } from "@/stores/viewer";
import { authError, isAdult, needsProfile, parseBirthDate, validCountry, validEmail } from "./account";
import { ApiError } from "./api";
import { messages } from "./messages";
import { fixtureFromData } from "./notifications";
import { queryClient } from "./query";
import { __resetSession, deleteAccount, signIn, signOut, useSessionStore } from "./session";

const errors = messages.fr.account.errors;

describe("formulaire de compte", () => {
  it("lit une date JJ/MM/AAAA et refuse les dates impossibles", () => {
    expect(parseBirthDate("31/12/2000")).toBe("2000-12-31");
    expect(parseBirthDate("1/2/1990")).toBe("1990-02-01");
    expect(parseBirthDate("30/02/2000")).toBeNull();
    expect(parseBirthDate("2000-12-31")).toBeNull();
  });

  it("contrôle les 18 ans révolus au jour près", () => {
    expect(isAdult("2007-01-15", "2025-01-15")).toBe(true);
    expect(isAdult("2007-01-16", "2025-01-15")).toBe(false);
  });

  it("valide e-mail et pays", () => {
    expect(validEmail(" a@b.fr ")).toBe(true);
    expect(validEmail("a@b")).toBe(false);
    expect(validCountry("FR")).toBe(true);
    expect(validCountry("fr")).toBe(false);
  });

  it("traduit les erreurs de l'API", () => {
    expect(authError(new ApiError(409, ""), errors, "register")).toBe(errors.emailTaken);
    expect(authError(new ApiError(401, ""), errors, "login")).toBe(errors.credentials);
    expect(authError(new ApiError(429, ""), errors, "login")).toBe(errors.tooMany);
    expect(authError(new ApiError(422, "réservée aux personnes de 18 ans et plus"), errors, "register")).toBe(errors.underage);
    expect(authError(new TypeError("réseau"), errors, "login")).toBe(errors.generic);
    expect(needsProfile({ detail: { code: "profile_required" } })).toBe(true);
    expect(needsProfile({ detail: "autre" })).toBe(false);
  });

  it("n'ouvre une fiche que pour un identifiant de match valide", () => {
    expect(fixtureFromData({ kind: "update", fixture_id: 42 })).toBe(42);
    expect(fixtureFromData({ fixture_id: "42" })).toBeNull();
    expect(fixtureFromData(null)).toBeNull();
  });
});

const me = (vip: boolean) => ({
  id: "u1",
  email: "a@b.fr",
  country: "FR",
  locale: "fr",
  created_at: "2025-01-15T12:00:00Z",
  providers: ["password"],
  vip,
  entitlements: [],
});

describe("session", () => {
  const json = (status: number, body?: unknown) =>
    new Response(body === undefined ? null : JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    });

  beforeEach(() => __resetSession());

  it("connexion : jeton en SecureStore, droits relus du serveur, contenu du lecteur anonyme oublié", async () => {
    const fetchSpy = jest.spyOn(globalThis, "fetch").mockImplementation(async () => json(200, me(true)));
    queryClient.setQueryData(["prediction", 7, "anon"], { data: {} });
    await signIn({ access_token: "a", refresh_token: "r", expires_in: 900, token_type: "bearer" });
    expect(await SecureStore.getItemAsync("statpulse.refresh_token")).toBe("r");
    expect(useSessionStore.getState().status).toBe("signed");
    expect(useViewerStore.getState().viewer).toBe("u1:vip");
    expect(queryClient.getQueryData(["prediction", 7, "anon"])).toBeUndefined();
    fetchSpy.mockRestore();
  });

  it("déconnexion et suppression : plus de jeton ni de compte en mémoire", async () => {
    const fetchSpy = jest.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.endsWith("/v1/me") && input instanceof Request && input.method === "DELETE") return json(204);
      if (url.endsWith("/v1/auth/logout")) return json(204);
      return json(200, me(false));
    });
    await signIn({ access_token: "a", refresh_token: "r", expires_in: 900, token_type: "bearer" });
    await signOut();
    expect(await SecureStore.getItemAsync("statpulse.refresh_token")).toBeNull();
    expect(useSessionStore.getState()).toMatchObject({ status: "anonymous", me: null });
    expect(useViewerStore.getState().viewer).toBe("anon");

    await signIn({ access_token: "a", refresh_token: "r2", expires_in: 900, token_type: "bearer" });
    expect(await deleteAccount()).toBe(true);
    expect(await SecureStore.getItemAsync("statpulse.refresh_token")).toBeNull();
    expect(useSessionStore.getState().status).toBe("anonymous");
    fetchSpy.mockRestore();
  });
});
