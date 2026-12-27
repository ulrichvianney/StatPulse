// Donner un avis (depuis Compte) : message, capture facultative avec accord explicite, version
// de l'app. Rien ne part sans « Envoyer », et la capture seulement si la case est cochée.
import { router } from "expo-router";
import { useEffect, useState } from "react";
import { Image, Pressable, Text, TextInput, View } from "react-native";
import { colors } from "@statpulse/ui-tokens";
import { Button, Checkbox } from "@/components/form";
import { BackIcon } from "@/components/icons";
import { LiveText, useLiveMessage } from "@/components/live-text";
import { Screen } from "@/components/screen";
import { appVersion, discardScreenshot, MAX_MESSAGE, pickScreenshot, platform, type Screenshot, sendFeedback } from "@/lib/feedback";
import { decimal } from "@/lib/format";
import { fill } from "@/lib/messages";
import { useSessionStore } from "@/lib/session";
import { useLargeText } from "@/lib/text-scale";
import { useLocale, useMessages } from "@/stores/locale";

export default function FeedbackScreen() {
  const t = useMessages();
  const f = t.account.feedback;
  const locale = useLocale();
  const stacked = useLargeText();
  const status = useSessionStore((s) => s.status);
  const [message, setMessage] = useState("");
  const [screenshot, setScreenshot] = useState<Screenshot | null>(null);
  const [consent, setConsent] = useState(false);
  const [picking, setPicking] = useState(false);
  const [busy, setBusy] = useState(false);
  // relu à chaque nouvel affichage, même si le même refus revient (live-text.tsx)
  const [error, setError, errorShown] = useLiveMessage();
  const [sent, setSent] = useState(false);

  // la copie laissée par le sélecteur dans le cache de l'app part dès que l'image n'est plus
  // jointe : remplacée, retirée, envoyée, ou écran quitté
  useEffect(() => () => discardScreenshot(screenshot), [screenshot]);

  const back = () => (router.canGoBack() ? router.back() : router.replace("/account"));

  const attach = async () => {
    setError(null);
    setPicking(true);
    const result = await pickScreenshot();
    setPicking(false);
    if (result.kind === "picked") {
      setScreenshot(result.screenshot);
      setConsent(false); // une nouvelle image demande un nouvel accord
    } else if (result.kind === "tooBig") setError(f.errors.tooBig);
    else if (result.kind === "failed") setError(f.errors.pickerFailed);
  };

  const remove = () => {
    setScreenshot(null);
    setConsent(false);
    setError(null);
  };

  const submit = async () => {
    setError(null);
    if (!message.trim()) return setError(f.errors.empty);
    if (screenshot && !consent) return setError(f.errors.consent);
    setBusy(true);
    const result = await sendFeedback(message, screenshot && consent ? { screenshot, consent: true } : null);
    setBusy(false);
    if (result === "sent") {
      setSent(true);
      setMessage("");
      remove();
      return;
    }
    const errors = {
      tooMany: f.errors.tooMany,
      tooManyScreenshots: f.errors.tooManyScreenshots,
      slowDown: f.errors.slowDown,
      unreadable: f.errors.unreadable,
      tooBig: f.errors.tooBig,
      signedOut: f.signIn,
      network: t.common.networkError,
      error: f.errors.generic,
    };
    setError(errors[result]);
  };
  const count = { n: decimal(message.length, locale, 0), max: decimal(MAX_MESSAGE, locale, 0) };

  return (
    <Screen>
      <Pressable onPress={back} accessibilityRole="button" accessibilityLabel={t.common.back} className="-ml-2.5 h-11 w-11 items-center justify-center">
        <BackIcon />
      </Pressable>
      <Text accessibilityRole="header" className="font-display text-3xl text-foreground">
        {f.title}
      </Text>
      {status === "loading" ? null : status !== "signed" ? (
        <Text className="font-body text-base text-soft">{f.signIn}</Text>
      ) : sent ? (
        <View className="gap-3">
          <LiveText className="rounded-md bg-primary-soft px-3 py-2 font-body text-md text-primary" testID="feedback-sent">
            {f.sent}
          </LiveText>
          <Button label={f.another} variant="secondary" onPress={() => setSent(false)} />
          <Button label={t.common.back} variant="secondary" onPress={back} />
        </View>
      ) : (
        <View className="gap-4">
          <Text className="font-body text-base text-soft">{f.intro}</Text>
          <View className="gap-1.5">
            <Text className="font-body-semibold text-md text-soft">{f.message}</Text>
            <TextInput
              accessibilityLabel={f.message}
              value={message}
              onChangeText={setMessage}
              editable={!busy}
              maxLength={MAX_MESSAGE}
              multiline
              textAlignVertical="top"
              placeholder={f.placeholder}
              placeholderTextColor={colors.subtle}
              testID="feedback-message"
              className="min-h-36 rounded-md border border-border bg-raised p-3 font-body text-base text-foreground"
            />
            <Text className="self-end font-body text-xs text-faint" accessibilityLabel={fill(f.counterSpoken, count)} testID="feedback-counter">
              {fill(f.counter, count)}
            </Text>
          </View>

          <View className="gap-3 rounded-card border border-border bg-surface p-4">
            {screenshot ? (
              <>
                {/* texte agrandi : aperçu puis boutons, l'un sous l'autre */}
                <View className={stacked ? "gap-3" : "flex-row gap-3"}>
                  <Image source={{ uri: screenshot.uri }} resizeMode="contain" alt={f.preview} accessibilityIgnoresInvertColors className="h-44 w-24 rounded-md bg-raised" testID="feedback-preview" />
                  <View className={stacked ? "gap-2" : "flex-1 justify-center gap-2"}>
                    <Button label={f.replace} variant="secondary" busy={picking} disabled={busy} onPress={attach} testID="feedback-replace" />
                    <Button label={f.remove} variant="secondary" disabled={busy || picking} onPress={remove} testID="feedback-remove" />
                  </View>
                </View>
                <Checkbox label={f.consent} hint={f.consentHint} checked={consent} disabled={busy} onChange={setConsent} testID="feedback-consent" />
              </>
            ) : (
              <Button label={f.attach} variant="secondary" busy={picking} disabled={busy} onPress={attach} testID="feedback-attach" />
            )}
          </View>

          <Text className="font-body text-xs text-faint">{fill(f.sentWith, { version: appVersion(), platform: platform() === "ios" ? "iOS" : "Android" })}</Text>
          {error ? (
            <LiveText key={`error-${errorShown}`} alert className="font-body text-md text-danger" testID="feedback-error">
              {error}
            </LiveText>
          ) : null}
          {/* l'appui lance l'envoi sans l'attendre : l'indicateur s'affiche aussitôt */}
          <Button label={f.send} onPress={() => void submit()} busy={busy} disabled={picking} testID="feedback-send" />
        </View>
      )}
    </Screen>
  );
}
