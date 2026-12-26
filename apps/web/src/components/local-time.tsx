"use client";
// Heure de coup d'envoi dans le fuseau du lecteur (règle 8). Le serveur rend l'heure UTC
// (fuseau indiqué) ; une fois dans le navigateur, l'heure locale la remplace.
import { useSyncExternalStore } from "react";

const subscribe = () => () => undefined;
const OPTIONS: Intl.DateTimeFormatOptions = { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" };

export function LocalTime({ iso, locale }: { iso: string; locale: "fr" | "en" }) {
  const inBrowser = useSyncExternalStore(subscribe, () => true, () => false);
  const tag = locale === "fr" ? "fr-FR" : "en-GB";
  const options = inBrowser ? OPTIONS : { ...OPTIONS, timeZone: "UTC", timeZoneName: "short" as const };
  return <time dateTime={iso}>{new Intl.DateTimeFormat(tag, options).format(new Date(iso))}</time>;
}
