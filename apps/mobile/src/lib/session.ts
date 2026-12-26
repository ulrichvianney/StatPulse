// Session : jeton de rafraîchissement dans SecureStore (jamais AsyncStorage), jeton d'accès en
// mémoire seulement. Le serveur reste la seule source de vérité pour les droits VIP (règle 4) :
// l'app relit `/v1/me` après chaque connexion ou achat.
import * as SecureStore from "expo-secure-store";
import { onlineManager } from "@tanstack/react-query";
import { create } from "zustand";
import { setViewer } from "@/stores/viewer";
import { api, refreshOnce, setTokenSource, type Schemas } from "./api";
import { queryClient } from "./query";

const REFRESH_KEY = "statpulse.refresh_token";
// marge avant l'expiration du jeton d'accès pour le renouveler sans attendre un 401
const EARLY_REFRESH_MS = 60_000;

type Status = "loading" | "anonymous" | "signed";

type SessionState = {
  status: Status;
  me: Schemas["Me"] | null;
};

export const useSessionStore = create<SessionState>()(() => ({
  status: "loading",
  me: null,
}));

let access: { token: string; expiresAt: number } | null = null;
// génération de session : un renouvellement lancé avant une déconnexion (ou une nouvelle
// connexion) ne doit pas réécrire de jeton à son retour
let generation = 0;

async function store(tokens: Schemas["Tokens"]) {
  access = { token: tokens.access_token, expiresAt: Date.now() + tokens.expires_in * 1000 };
  await SecureStore.setItemAsync(REFRESH_KEY, tokens.refresh_token);
}

async function clear() {
  generation += 1;
  access = null;
  await SecureStore.deleteItemAsync(REFRESH_KEY).catch(() => undefined);
  queryClient.removeQueries({ queryKey: ["me"] });
  useSessionStore.setState({ status: "anonymous", me: null });
  setViewer("anon");
}

/** Renouvelle le jeton d'accès (appelé une seule fois à la fois, via `refreshOnce`). */
async function renew(): Promise<string | null> {
  const started = generation;
  try {
    const refreshToken = await SecureStore.getItemAsync(REFRESH_KEY);
    if (!refreshToken) return null;
    // route d'authentification : le middleware n'y ajoute pas de jeton et ne la rejoue pas
    const { data, response } = await api.POST("/v1/auth/refresh", { body: { refresh_token: refreshToken } });
    if (started !== generation) return null; // déconnecté ou reconnecté entre-temps
    if (data) {
      await store(data);
      // session reprise après un démarrage hors ligne : relire le compte
      const session = useSessionStore.getState();
      if (session.status === "signed" && !session.me) void reloadMe();
      return data.access_token;
    }
    if (response.status === 401) await clear(); // jeton révoqué ou expiré : déconnecté
    return null;
  } catch {
    return null; // hors ligne : on garde la session, on réessaiera
  }
}

setTokenSource({
  access: async () => {
    // jeton valide (y compris juste après la connexion, avant que le compte soit relu)
    if (access && access.expiresAt - EARLY_REFRESH_MS >= Date.now()) return access.token;
    if (!access && useSessionStore.getState().status === "anonymous") return null;
    // jeton absent (démarrage hors ligne) ou bientôt expiré : renouvelé avant d'envoyer
    return (await refreshOnce()) ?? access?.token ?? null;
  },
  refresh: renew,
});

// retour du réseau avec une session reprise hors ligne : renouvelle le jeton et relit le compte
onlineManager.subscribe((online) => {
  const { status, me } = useSessionStore.getState();
  if (online && status === "signed" && !me) void refreshOnce();
});

/** Relit le compte et ses droits depuis le serveur. */
export async function reloadMe(): Promise<Schemas["Me"] | null> {
  const { data, response } = await api.GET("/v1/me");
  if (data) {
    useSessionStore.setState({ status: "signed", me: data });
    setViewer(`${data.id}:${data.vip ? "vip" : "free"}`);
    queryClient.setQueryData(["me"], data);
    return data;
  }
  if (response.status === 401) await clear();
  return null;
}

/** Au démarrage : reprend la session enregistrée, sinon lecteur anonyme. */
export async function restoreSession() {
  const hasToken = Boolean(await SecureStore.getItemAsync(REFRESH_KEY).catch(() => null));
  if (!hasToken) {
    useSessionStore.setState({ status: "anonymous" });
    return;
  }
  const token = await refreshOnce();
  if (!token) {
    // hors ligne avec un jeton : session gardée, contenu filtré en attendant le réseau
    if (await SecureStore.getItemAsync(REFRESH_KEY).catch(() => null))
      useSessionStore.setState({ status: "signed" });
    return;
  }
  await reloadMe();
}

/** Après connexion ou inscription réussie. */
export async function signIn(tokens: Schemas["Tokens"]) {
  generation += 1;
  await store(tokens);
  await reloadMe();
}

/** Déconnexion : révoque le jeton côté serveur (si joignable), puis efface tout localement. */
export async function signOut() {
  const refreshToken = await SecureStore.getItemAsync(REFRESH_KEY).catch(() => null);
  if (refreshToken) await api.POST("/v1/auth/logout", { body: { refresh_token: refreshToken } }).catch(() => undefined);
  await clear();
}

/** Suppression du compte (serveur), puis nettoyage local. */
export async function deleteAccount(): Promise<boolean> {
  const { response } = await api.DELETE("/v1/me");
  if (response.status !== 204) return false;
  await clear();
  return true;
}

/** Pour les tests. */
export function __resetSession() {
  generation += 1;
  access = null;
  useSessionStore.setState({ status: "loading", me: null });
  setViewer("anon");
}
