// Sign in with Apple : le code d'autorisation part avec le jeton d'identité, y compris au second
// envoi (profil de la première connexion), pour que le serveur puisse révoquer l'autorisation à
// la suppression du compte.
import { fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import * as AppleAuthentication from "expo-apple-authentication";
import { api } from "@/lib/api";
import { messages } from "@/lib/messages";
import { SocialButtons, socialBody } from "./social-sign-in";

jest.mock("expo-apple-authentication", () => ({
  isAvailableAsync: jest.fn(async () => true),
  signInAsync: jest.fn(),
  AppleAuthenticationScope: { EMAIL: 1 },
}));

const props = () => ({
  locale: "fr" as const,
  onTokens: jest.fn(async () => undefined),
  onProfileRequired: jest.fn(),
  onError: jest.fn(),
  needsProfile: (error: unknown) => (error as { code?: string } | undefined)?.code === "profile_required",
});

let post: jest.SpyInstance;
afterEach(() => post?.mockRestore());

it("le corps envoyé porte le code d'Apple, jamais un code vide", () => {
  expect(socialBody({ provider: "apple", idToken: "id", authorizationCode: "code" })).toEqual({
    id_token: "id",
    authorization_code: "code",
  });
  expect(socialBody({ provider: "google", idToken: "id" })).toEqual({ id_token: "id" });
  expect(socialBody({ provider: "apple", idToken: "id", authorizationCode: "" })).toEqual({ id_token: "id" });
});

it("Apple : jeton et code envoyés ensemble, puis gardés pour le profil de la première connexion", async () => {
  jest.mocked(AppleAuthentication.signInAsync).mockResolvedValue({
    identityToken: "id-apple",
    authorizationCode: "code-apple",
  } as never);
  post = jest
    .spyOn(api, "POST")
    .mockResolvedValue({ data: undefined, error: { code: "profile_required" }, response: { status: 422 } } as never);
  const p = props();
  await render(<SocialButtons {...p} />);
  await fireEvent.press(await screen.findByRole("button", { name: messages.fr.account.apple }));
  await waitFor(() => expect(p.onProfileRequired).toHaveBeenCalled());
  expect(post).toHaveBeenCalledWith("/v1/auth/apple", {
    body: { id_token: "id-apple", authorization_code: "code-apple", locale: "fr" },
  });
  expect(p.onProfileRequired).toHaveBeenCalledWith({
    provider: "apple",
    idToken: "id-apple",
    authorizationCode: "code-apple",
  });
});
