"use client";
// Heure dans le fuseau du lecteur (règle 8). Le serveur rend l'heure UTC (fuseau indiqué) ;
// une fois dans le navigateur, l'heure locale la remplace.
import { useSyncExternalStore } from "react";

const subscribe = () => () => undefined;
const FORMATS: Record<"kickoff" | "long", Intl.DateTimeFormatOptions> = {
  kickoff: { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" },
  long: { day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit" },
};

export function LocalTime({ iso, locale, format = "kickoff" }: { iso: string; locale: "fr" | "en"; format?: "kickoff" | "long" }) {
  const inBrowser = useSyncExternalStore(subscribe, () => true, () => false);
  const tag = locale === "fr" ? "fr-FR" : "en-GB";
  const base = FORMATS[format];
  const options = inBrowser ? base : { ...base, timeZone: "UTC", timeZoneName: "short" as const };
  return <time dateTime={iso}>{new Intl.DateTimeFormat(tag, options).format(new Date(iso))}</time>;
}
