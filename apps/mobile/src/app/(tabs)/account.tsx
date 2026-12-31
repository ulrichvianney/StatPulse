// Compte : connexion ou inscription (e-mail, Apple, Google), puis profil, abonnement (lu sur le
// serveur), notifications, jeu responsable, avis, langue, pages d'information, suppression en
// 2 temps.
import { Link } from "expo-router";
import * as WebBrowser from "expo-web-browser";
import { useState } from "react";
import { ActivityIndicator, Pressable, Switch, Text, TextInput, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { Segmented } from "@/components/chips";
import { Button, Field } from "@/components/form";
import { ForwardIcon } from "@/components/icons";
import { LiveText, useAnnounce, useLiveMessage } from "@/components/live-text";
import { Screen } from "@/components/screen";
import { LoadingNote, SkeletonCard } from "@/components/states";
import { SocialButtons, socialBody, type SocialPending } from "@/components/social-sign-in";
import { authError, countryChoices, isAdult, needsProfile, parseBirthDate, PASSWORD_MIN, validCountry, validEmail } from "@/lib/account";
import { queryClient } from "@/lib/query";
import { api, apiError } from "@/lib/api";
import { localIsoDay, shortDateTime } from "@/lib/format";
import { countryName } from "@/lib/legal";
import { fill } from "@/lib/messages";
import { enablePush, type PushResult, unregisterDevice } from "@/lib/notifications";
import { useAppConfig, useNotificationPreferences, useResponsibleGaming } from "@/lib/queries";
import { deleteAccount, signIn, signOut, useSessionStore } from "@/lib/session";
import { useLargeText } from "@/lib/text-scale";
import { useLocale, useLocaleStore, useMessages } from "@/stores/locale";

const HELP_URL = "https://www.joueurs-info-service.fr/";

export default function AccountScreen() {
  const t = useMessages();
  const status = useSessionStore((s) => s.status);
  const [notice, setNotice] = useState<string | null>(null);
  return (
    <Screen>
      <Text accessibilityRole="header" className="font-display text-3xl text-foreground">
        {t.account.title}
      </Text>
      {notice ? (
        <LiveText className="rounded-md bg-primary-soft px-3 py-2 font-body text-md text-primary">{notice}</LiveText>
      ) : null}
      {status === "loading" ? <Loading /> : status === "anonymous" ? <AuthForm /> : <Profile onDeleted={() => setNotice(t.account.deletion.done)} />}
      {status === "signed" ? (
        <>
          <NotificationSettings />
          <ResponsibleGaming />
          <FeedbackEntry />
        </>
      ) : null}
      <Language />
      <About />
    </Screen>
  );
}

// --------------------------------------------------------------------------- formulaires

function Loading() {
  return (
    <View className="gap-3">
      <LoadingNote />
      <SkeletonCard />
    </View>
  );
}

function ProfileFields({
  birth,
  setBirth,
  country,
  setCountry,
}: {
  birth: string;
  setBirth: (v: string) => void;
  country: string;
  setCountry: (v: string) => void;
}) {
  const t = useMessages();
  const { choices, other: allowOther } = countryChoices(useAppConfig().data?.data.launch_countries);
  const other = !choices.includes(country);
  return (
    <>
      <Field label={t.account.birthDate} value={birth} onChangeText={setBirth} keyboardType="numbers-and-punctuation" testID="birth-date" />
      <View className="gap-1.5">
        <Text className="font-body-semibold text-md text-soft">{t.account.country}</Text>
        <View className="flex-row flex-wrap gap-2">
          {choices.map((c) => (
            <Pressable
              key={c}
              onPress={() => setCountry(c)}
              testID={`country-${c}`}
              accessibilityRole="radio"
              accessibilityLabel={countryName(t, c)}
              accessibilityState={{ checked: country === c }}
              className={`min-h-11 min-w-12 items-center justify-center rounded-chip border px-3 ${
                country === c ? "border-primary bg-primary" : "border-border bg-surface"
              }`}
            >
              <Text className={`font-body-semibold text-md ${country === c ? "text-on-primary" : "text-soft"}`}>{c}</Text>
            </Pressable>
          ))}
        </View>
        {allowOther ? (
          <TextInput
            accessibilityLabel={t.account.countryOther}
            placeholder={t.account.countryOther}
            placeholderTextColor={colors.subtle}
            autoCapitalize="characters"
            maxLength={2}
            value={other ? country : ""}
            onChangeText={(v) => setCountry(v.toUpperCase())}
            className="min-h-12 rounded-md border border-border bg-raised px-3 font-body text-base text-foreground"
          />
        ) : null}
      </View>
      <Text className="font-body text-xs text-faint">{t.account.adultNotice}</Text>
    </>
  );
}

/** Contrôle local de la date et du pays (le serveur refait le contrôle 18+). */
function checkProfile(
  birth: string,
  country: string,
  launch: readonly string[],
  t: ReturnType<typeof useMessages>,
): { birth_date: string; country: string } | string {
  const date = parseBirthDate(birth);
  if (!date) return t.account.errors.date;
  if (!isAdult(date, localIsoDay(new Date()))) return t.account.errors.underage;
  if (!validCountry(country, launch)) return launch.length ? t.account.errors.countryPick : t.account.errors.country;
  return { birth_date: date, country };
}

export function AuthForm() {
  const t = useMessages();
  const locale = useLocale();
  const [mode, setMode] = useState<"register" | "login">("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [birth, setBirth] = useState("");
  const [country, setCountry] = useState("FR");
  const [error, setError, errorShown] = useLiveMessage();
  const [info, setInfo, infoShown] = useLiveMessage();
  const [busy, setBusy] = useState(false);
  const [forgotBusy, setForgotBusy] = useState(false);
  const [pending, setPending] = useState<SocialPending | null>(null);
  const launch = useAppConfig().data?.data.launch_countries ?? [];

  // mot de passe oublié : lien par e-mail vers le site (même réponse que le compte existe ou non)
  const forgot = async () => {
    setError(null);
    setInfo(null);
    if (!validEmail(email)) return setError(t.account.errors.email);
    setForgotBusy(true);
    try {
      const { response } = await api.POST("/v1/auth/password-reset-request", { body: { email: email.trim(), locale } });
      if (response.status === 202) setInfo(t.account.forgotSent);
      else setError(response.status === 429 ? t.account.forgotTooMany : t.account.errors.generic);
    } catch {
      setError(t.common.networkError);
    } finally {
      setForgotBusy(false);
    }
  };

  const submit = async () => {
    setError(null);
    if (!validEmail(email)) return setError(t.account.errors.email);
    if (mode === "register" && password.length < PASSWORD_MIN) return setError(t.account.errors.password);
    let profile: { birth_date: string; country: string } | null = null;
    if (mode === "register") {
      const checked = checkProfile(birth, country, launch, t);
      if (typeof checked === "string") return setError(checked);
      profile = checked;
    }
    setBusy(true);
    try {
      const result =
        mode === "register" && profile
          ? await api.POST("/v1/auth/register", { body: { email: email.trim(), password, locale, ...profile } })
          : await api.POST("/v1/auth/login", { body: { email: email.trim(), password } });
      if (result.data) await signIn(result.data);
      else setError(authError(apiError(result.response.status, result.error), t.account.errors, mode));
    } catch {
      setError(t.common.networkError);
    } finally {
      setBusy(false);
    }
  };

  const finishSocial = async () => {
    if (!pending) return;
    const checked = checkProfile(birth, country, launch, t);
    if (typeof checked === "string") return setError(checked);
    setBusy(true);
    setError(null);
    try {
      const path = pending.provider === "apple" ? "/v1/auth/apple" : "/v1/auth/google";
      const result = await api.POST(path, { body: { ...socialBody(pending), locale, ...checked } });
      if (result.data) {
        setPending(null);
        await signIn(result.data);
      } else
        setError(authError(apiError(result.response.status, result.error), t.account.errors, "register"));
    } catch {
      setError(t.common.networkError);
    } finally {
      setBusy(false);
    }
  };

  if (pending) {
    return (
      <View className="gap-4 rounded-card border border-border bg-surface p-4">
        <Text accessibilityRole="header" className="font-display-semibold text-xl text-foreground">
          {t.account.profileTitle}
        </Text>
        <Text className="font-body text-base text-soft">{t.account.profileBody}</Text>
        <ProfileFields birth={birth} setBirth={setBirth} country={country} setCountry={setCountry} />
        {error ? <LiveText key={`error-${errorShown}`} alert className="font-body text-md text-danger">{error}</LiveText> : null}
        <Button label={t.account.continue} onPress={finishSocial} busy={busy} />
        <Button label={t.account.cancel} onPress={() => setPending(null)} variant="secondary" />
      </View>
    );
  }

  return (
    <View className="gap-4 rounded-card border border-border bg-surface p-4">
      <Text className="font-body text-base text-soft">{t.account.intro}</Text>
      <Segmented
        options={(["register", "login"] as const).map((m) => ({ value: m, label: t.account.modes[m] }))}
        selected={mode}
        onSelect={(m) => {
          setMode(m);
          setError(null);
          setInfo(null);
        }}
        testIDPrefix="auth"
      />
      <Field label={t.account.email} value={email} onChangeText={setEmail} autoCapitalize="none" autoComplete="email" keyboardType="email-address" testID="email" />
      <Field
        label={t.account.password}
        hint={mode === "register" ? t.account.passwordHint : undefined}
        value={password}
        onChangeText={setPassword}
        secureTextEntry
        autoComplete={mode === "register" ? "new-password" : "current-password"}
        testID="password"
      />
      {mode === "register" ? <ProfileFields birth={birth} setBirth={setBirth} country={country} setCountry={setCountry} /> : null}
      {mode === "login" ? (
        <Pressable
          onPress={forgot}
          disabled={forgotBusy}
          accessibilityRole="button"
          accessibilityLabel={t.account.forgot}
          accessibilityState={{ busy: forgotBusy, disabled: forgotBusy }}
          testID="auth-forgot"
          className="min-h-11 flex-row items-center gap-2 self-start"
        >
          {forgotBusy ? <ActivityIndicator size="small" color={colors.primary} /> : null}
          <Text className="font-body-semibold text-md text-primary underline">{t.account.forgot}</Text>
        </Pressable>
      ) : null}
      {info ? <LiveText key={`info-${infoShown}`} className="font-body text-md text-soft" testID="auth-info">{info}</LiveText> : null}
      {error ? <LiveText key={`error-${errorShown}`} alert className="font-body text-md text-danger" testID="auth-error">{error}</LiveText> : null}
      <Button label={mode === "register" ? t.account.submitRegister : t.account.submitLogin} onPress={submit} busy={busy} testID="auth-submit" />
      <SocialButtons
        locale={locale}
        onTokens={signIn}
        onProfileRequired={(p) => {
          setError(null);
          setPending(p);
        }}
        onError={() => setError(t.account.errors.generic)}
        needsProfile={needsProfile}
      />
    </View>
  );
}

// --------------------------------------------------------------------------- connecté

function Profile({ onDeleted }: { onDeleted: () => void }) {
  const t = useMessages();
  const locale = useLocale();
  const me = useSessionStore((s) => s.me);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError, errorShown] = useLiveMessage();
  if (!me) return <Loading />;
  const vip = me.entitlements.find((e) => e.active);
  const who = me.email ?? me.providers.map((p) => t.account.providers[p]).join(", ");

  const remove = async () => {
    setBusy(true);
    setError(null);
    // les appareils du compte sont supprimés par le serveur avec lui
    const ok = await deleteAccount().catch(() => false);
    setBusy(false);
    if (ok) onDeleted();
    else setError(t.account.deletion.error);
  };

  return (
    <View className="gap-4">
      <View className="gap-3 rounded-card border border-border bg-surface p-4" testID="profile">
        <Text className="font-body-semibold text-base text-foreground">{fill(t.account.signedAs, { who })}</Text>
        <View className="flex-row flex-wrap items-center justify-between gap-x-3" accessible>
          <Text className="font-body text-md text-muted">{t.account.plan}</Text>
          <Text className={`font-body-bold text-md ${me.vip ? "text-primary" : "text-soft"}`} testID="plan">
            {me.vip
              ? vip?.expires_at
                ? fill(t.account.planVipUntil, { date: shortDateTime(vip.expires_at, locale) })
                : t.account.planVip
              : t.account.planFree}
          </Text>
        </View>
        <Text className="font-body text-xs text-faint">{t.account.planNote}</Text>
        {!me.vip ? (
          <Link href="/vip" asChild>
            <Pressable accessibilityRole="button" testID="see-vip" className="min-h-11 flex-row items-center justify-between">
              <Text className="font-body-semibold text-md text-primary">{t.account.seeVip}</Text>
              <ForwardIcon size={18} color={colors.primary} />
            </Pressable>
          </Link>
        ) : null}
        <Button
          label={t.account.logout}
          variant="secondary"
          testID="logout"
          onPress={async () => {
            await unregisterDevice();
            await signOut();
          }}
        />
      </View>
      <View className="gap-3 rounded-card border border-border bg-surface p-4">
        {!confirming ? (
          <Button label={t.account.deletion.button} variant="danger" onPress={() => setConfirming(true)} testID="delete-start" />
        ) : (
          <>
            <Text accessibilityRole="header" className="font-display-semibold text-lg text-foreground">
              {t.account.deletion.title}
            </Text>
            <Text className="font-body text-md text-soft">{t.account.deletion.body}</Text>
            {error ? <LiveText key={`error-${errorShown}`} alert className="font-body text-md text-danger">{error}</LiveText> : null}
            <Button label={t.account.deletion.confirm} variant="danger" busy={busy} onPress={remove} testID="delete-confirm" />
            <Button label={t.account.cancel} variant="secondary" onPress={() => setConfirming(false)} />
          </>
        )}
      </View>
    </View>
  );
}

function Toggle({ label, hint, value, onChange }: { label: string; hint: string; value: boolean; onChange: (v: boolean) => void }) {
  return (
    <View className="flex-row items-center gap-3 border-t border-border pt-3">
      {/* lu par l'interrupteur (libellé et indication) : un seul arrêt, sans répétition */}
      <View className="flex-1 gap-0.5" importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
        <Text className="font-body-semibold text-md text-foreground">{label}</Text>
        <Text className="font-body text-sm text-muted">{hint}</Text>
      </View>
      <Switch
        accessibilityLabel={label}
        accessibilityHint={hint}
        value={value}
        onValueChange={onChange}
        trackColor={{ false: colors.raised, true: colors.primary }}
        thumbColor={colors.foreground}
      />
    </View>
  );
}

const PUSH_MESSAGE: Record<Exclude<PushResult, "registered">, "denied" | "unconfigured" | "unavailable" | "error"> = {
  denied: "denied",
  unconfigured: "unconfigured",
  unavailable: "unavailable",
  error: "error",
};

export function NotificationSettings() {
  const t = useMessages();
  const locale = useLocale();
  const prefs = useNotificationPreferences();
  const [message, setMessage, messageShown] = useLiveMessage();

  const update = async (patch: Partial<{ followed_updates: boolean; new_predictions: boolean }>) => {
    if (!prefs.data) return;
    const next = { ...prefs.data, ...patch };
    // la permission n'est demandée qu'ici : quand l'utilisateur active une alerte
    if (Object.values(patch).some(Boolean)) {
      const result = await enablePush(locale);
      setMessage(result === "registered" ? null : t.account.notifications[PUSH_MESSAGE[result]]);
    }
    try {
      const { data } = await api.PUT("/v1/me/notifications", { body: next });
      if (data) queryClient.setQueryData(["me", "notifications"], data);
      else setMessage(t.account.errors.generic);
    } catch {
      setMessage(t.common.networkError);
    }
  };

  return (
    <View className="gap-3 rounded-card border border-border bg-surface p-4" testID="notification-settings">
      <Text accessibilityRole="header" className="font-body-semibold text-base text-foreground">
        {t.account.notifications.title}
      </Text>
      {prefs.data ? (
        <>
          <Toggle
            label={t.account.notifications.followed}
            hint={t.account.notifications.followedHint}
            value={prefs.data.followed_updates}
            onChange={(v) => update({ followed_updates: v })}
          />
          <Toggle
            label={t.account.notifications.newPredictions}
            hint={t.account.notifications.newPredictionsHint}
            value={prefs.data.new_predictions}
            onChange={(v) => update({ new_predictions: v })}
          />
        </>
      ) : (
        <View className="gap-3">
          <LoadingNote />
          <SkeletonCard lines={2} />
        </View>
      )}
      {message ? (
        <LiveText key={`message-${messageShown}`} alert className="font-body text-sm text-warning" testID="notifications-message">
          {message}
        </LiveText>
      ) : null}
    </View>
  );
}

const PAUSES = [
  { key: "pauseDay", days: 1 },
  { key: "pauseWeek", days: 7 },
  { key: "pauseMonth", days: 30 },
] as const;

export function ResponsibleGaming() {
  const t = useMessages();
  const locale = useLocale();
  const rg = useResponsibleGaming();
  const [error, setError, errorShown] = useLiveMessage();
  const r = t.account.responsible;
  // texte agrandi : le plafond passe sous son libellé et les pauses s'empilent, plutôt que
  // de couper « Notifications » ou « 30 jours » au milieu
  const stacked = useLargeText();

  const save = async (body: { daily_notification_cap: number; paused_until?: string | null }) => {
    setError(null);
    try {
      const { data, response } = await api.PUT("/v1/me/responsible-gaming", { body });
      if (data) queryClient.setQueryData(["me", "responsible-gaming"], data);
      else setError(response.status === 409 ? r.pauseNote : t.account.errors.generic);
    } catch {
      setError(t.common.networkError);
    }
  };

  const cap = rg.data?.daily_notification_cap ?? 0;
  const pausedUntil = rg.data?.paused ? rg.data.paused_until : null;
  const capText = cap === 0 ? r.capNone : fill(r.capValue, { n: cap });
  const pausedText = pausedUntil ? fill(r.pausedUntil, { date: shortDateTime(pausedUntil, locale) }) : null;
  // valeurs réglées (− et +, pause) : lues par TalkBack (région live), annoncées à VoiceOver ;
  // pas à l'ouverture de l'écran (`initial: false`), "" = chargé, sans pause en cours
  useAnnounce(rg.data ? fill(r.capSpoken, { label: r.cap, value: capText }) : null, { initial: false });
  useAnnounce(rg.data ? (pausedText ?? "") : null, { initial: false });
  return (
    <View className="gap-3 rounded-card border border-border bg-surface p-4" testID="responsible-gaming">
      <Text accessibilityRole="header" className="font-body-semibold text-base text-foreground">
        {r.title}
      </Text>
      <Text className="font-body text-md text-soft">{r.intro}</Text>
      {rg.data ? (
        <>
          <View
            className={`gap-3 border-t border-border pt-3 ${stacked ? "" : "flex-row flex-wrap items-center"}`}
            testID={stacked ? "cap-stacked" : undefined}
          >
            {/* petit écran : les boutons passent sous le libellé plutôt que de l'écraser */}
            <Text className={`font-body-semibold text-md text-foreground ${stacked ? "" : "min-w-28 flex-1"}`}>{r.cap}</Text>
            <View className="flex-row items-center gap-3">
              <Stepper label={r.decrease} sign="−" disabled={cap <= 0} onPress={() => save({ daily_notification_cap: cap - 1, paused_until: pausedUntil })} />
              <Text className="min-w-20 text-center font-display-semibold text-md text-foreground" accessibilityLiveRegion="polite">
                {capText}
              </Text>
              <Stepper label={r.increase} sign="+" disabled={cap >= 10} onPress={() => save({ daily_notification_cap: cap + 1, paused_until: pausedUntil })} />
            </View>
          </View>
          <View className="gap-2 border-t border-border pt-3">
            <Text className="font-body-semibold text-md text-foreground">{r.pause}</Text>
            <View className={`gap-2 ${stacked ? "" : "flex-row"}`}>
              {PAUSES.map((p) => (
                <Pressable
                  key={p.key}
                  accessibilityRole="button"
                  onPress={() =>
                    save({
                      daily_notification_cap: cap,
                      paused_until: new Date(Date.now() + p.days * 86_400_000).toISOString(),
                    })
                  }
                  className={`min-h-11 items-center justify-center rounded-pill border border-border-strong px-3 active:bg-raised ${stacked ? "" : "flex-1"}`}
                >
                  <Text className="font-body-semibold text-md text-foreground">{r[p.key]}</Text>
                </Pressable>
              ))}
            </View>
            {pausedText ? (
              <Text className="font-body text-sm text-primary" accessibilityLiveRegion="polite" testID="paused-until">
                {pausedText}
              </Text>
            ) : null}
            <Text className="font-body text-xs text-faint">{r.pauseNote}</Text>
          </View>
        </>
      ) : (
        <View className="gap-3">
          <LoadingNote />
          <SkeletonCard lines={2} />
        </View>
      )}
      {error ? <LiveText key={`error-${errorShown}`} alert className="font-body text-sm text-warning">{error}</LiveText> : null}
      <Text className="font-body text-sm text-soft">{r.help}</Text>
      <Pressable accessibilityRole="link" onPress={() => WebBrowser.openBrowserAsync(HELP_URL)} className="min-h-11 justify-center">
        <Text className="font-body-semibold text-md text-primary">{r.helpLink}</Text>
      </Pressable>
    </View>
  );
}

function Stepper({ label, sign, disabled, onPress }: { label: string; sign: string; disabled: boolean; onPress: () => void }) {
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{ disabled }}
      className={`h-11 w-11 items-center justify-center rounded-full border border-border-strong ${disabled ? "opacity-40" : "active:bg-raised"}`}
    >
      <Text className="font-display text-lg text-foreground">{sign}</Text>
    </Pressable>
  );
}

function FeedbackEntry() {
  const t = useMessages();
  const f = t.account.feedback;
  return (
    <Link href="/feedback" asChild>
      <Pressable
        accessibilityRole="button"
        // libellé seul : sinon le texte enfant et l'indication liraient deux fois la même phrase
        accessibilityLabel={f.entry}
        accessibilityHint={f.entryHint}
        testID="feedback-entry"
        className="min-h-12 flex-row items-center gap-3 rounded-card border border-border bg-surface p-4 active:bg-raised"
      >
        <View className="flex-1 gap-0.5">
          <Text className="font-body-semibold text-base text-foreground">{f.entry}</Text>
          <Text className="font-body text-sm text-muted">{f.entryHint}</Text>
        </View>
        <ForwardIcon size={18} color={colors.muted} />
      </Pressable>
    </Link>
  );
}

// --------------------------------------------------------------------------- toujours visibles

function Language() {
  const t = useMessages();
  const locale = useLocale();
  const toggle = useLocaleStore((s) => s.toggleLocale);
  return (
    <View className="flex-row items-center justify-between rounded-card border border-border bg-surface p-4">
      <Text className="font-body-semibold text-base text-foreground">{t.account.language}</Text>
      <Pressable
        onPress={toggle}
        testID="language-toggle"
        accessibilityRole="button"
        accessibilityLabel={t.account.switchLanguage}
        className="min-h-11 min-w-11 items-center justify-center rounded-md border border-border px-3 active:bg-raised"
      >
        <Text className="font-body-semibold text-md text-foreground">{locale === "fr" ? "EN" : "FR"}</Text>
      </Pressable>
    </View>
  );
}

const PAGES = ["methodology", "terms", "privacy", "legal"] as const;

function About() {
  const t = useMessages();
  return (
    <View className="rounded-card border border-border bg-surface px-4 py-2">
      <Text accessibilityRole="header" className="py-2 font-body-semibold text-base text-foreground">
        {t.account.about.title}
      </Text>
      {PAGES.map((page) => (
        <Link key={page} href={{ pathname: "/info/[page]", params: { page } }} asChild>
          <Pressable accessibilityRole="link" className="min-h-12 flex-row items-center justify-between border-t border-border">
            <Text className="font-body text-md text-soft">{t.account.about[page]}</Text>
            <ForwardIcon size={18} color={colors.muted} />
          </Pressable>
        </Link>
      ))}
      <Text className="py-3 font-body text-xs text-faint">{t.common.legalShort}</Text>
    </View>
  );
}
