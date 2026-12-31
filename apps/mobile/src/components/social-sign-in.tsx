// Connexion Apple (iOS) et Google. Chaque bouton n'apparaît que si le fournisseur est configuré :
// identifiants clients publics (non secrets) dans `EXPO_PUBLIC_GOOGLE_*_CLIENT_ID`. Le jeton
// d'identité est vérifié par le serveur (`/v1/auth/apple`, `/v1/auth/google`). Pour Apple, le
// code d'autorisation part avec lui : le serveur l'échange contre le jeton qu'il révoque à la
// suppression du compte (exigence d'Apple).
import * as AppleAuthentication from "expo-apple-authentication";
import * as Google from "expo-auth-session/providers/google";
import * as WebBrowser from "expo-web-browser";
import { useEffect, useState } from "react";
import { Platform, Pressable, Text, View } from "react-native";
import { api, type Schemas } from "@/lib/api";
import type { Locale } from "@/lib/messages";
import { useMessages } from "@/stores/locale";

WebBrowser.maybeCompleteAuthSession();

export type SocialPending = { provider: "apple" | "google"; idToken: string; authorizationCode?: string };

type Props = {
  locale: Locale;
  onTokens: (tokens: Schemas["Tokens"]) => Promise<void>;
  onProfileRequired: (pending: SocialPending) => void;
  onError: () => void;
  needsProfile: (error: unknown) => boolean;
};

const GOOGLE = {
  androidClientId: process.env.EXPO_PUBLIC_GOOGLE_ANDROID_CLIENT_ID,
  iosClientId: process.env.EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID,
  webClientId: process.env.EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID,
};
const googleConfigured = Platform.OS === "ios" ? Boolean(GOOGLE.iosClientId) : Boolean(GOOGLE.androidClientId);

export function socialBody(pending: SocialPending) {
  return {
    id_token: pending.idToken,
    ...(pending.authorizationCode ? { authorization_code: pending.authorizationCode } : {}),
  };
}

async function exchange(pending: SocialPending, props: Props) {
  const path = pending.provider === "apple" ? "/v1/auth/apple" : "/v1/auth/google";
  const { data, error } = await api.POST(path, { body: { ...socialBody(pending), locale: props.locale } });
  if (data) await props.onTokens(data);
  else if (props.needsProfile(error)) props.onProfileRequired(pending);
  else props.onError();
}

export function SocialButtons(props: Props) {
  const t = useMessages();
  const [apple, setApple] = useState(false);
  useEffect(() => {
    if (Platform.OS === "ios") AppleAuthentication.isAvailableAsync().then(setApple, () => setApple(false));
  }, []);
  if (!apple && !googleConfigured) return null;
  return (
    <View className="gap-3">
      <Text className="text-center font-body text-sm text-muted">{t.account.or}</Text>
      {apple ? (
        <SocialButton
          label={t.account.apple}
          onPress={async () => {
            try {
              const credential = await AppleAuthentication.signInAsync({
                requestedScopes: [AppleAuthentication.AppleAuthenticationScope.EMAIL],
              });
              if (credential.identityToken)
                await exchange(
                  {
                    provider: "apple",
                    idToken: credential.identityToken,
                    authorizationCode: credential.authorizationCode ?? undefined,
                  },
                  props,
                );
            } catch (e) {
              if ((e as { code?: string }).code !== "ERR_REQUEST_CANCELED") props.onError();
            }
          }}
        />
      ) : null}
      {googleConfigured ? <GoogleButton {...props} /> : null}
    </View>
  );
}

function GoogleButton(props: Props) {
  const t = useMessages();
  const [request, response, prompt] = Google.useIdTokenAuthRequest(GOOGLE);
  useEffect(() => {
    if (response?.type !== "success") return;
    const idToken = response.params.id_token;
    if (idToken) exchange({ provider: "google", idToken }, props).catch(props.onError);
    else props.onError();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- une seule fois par réponse
  }, [response]);
  return <SocialButton label={t.account.google} disabled={!request} onPress={() => prompt()} />;
}

function SocialButton({ label, onPress, disabled }: { label: string; onPress: () => void; disabled?: boolean }) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      className={`min-h-12 items-center justify-center rounded-pill border border-border-strong bg-surface ${disabled ? "opacity-60" : "active:opacity-80"}`}
    >
      <Text className="font-body-bold text-base text-foreground">{label}</Text>
    </Pressable>
  );
}
