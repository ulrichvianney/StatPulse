// Captures des stores (docs/stores/captures.md), produites par .maestro/captures/ : formats de
// Google Play vérifiés, et copie en PNG 24 bits (sans couche alpha) quand la capture en a une,
// Google Play n'acceptant que le PNG 24 bits ou le JPEG.
import { deflateSync, inflateSync } from "node:zlib";

import { Findings } from "./findings.ts";

export const SCREENS = ["1-matchs", "2-probabilites", "3-pourquoi", "4-absences", "5-track-record", "6-vip", "7-compte"];
const REQUIRED = ["1-matchs", "2-probabilites", "3-pourquoi", "5-track-record", "6-vip", "7-compte"];

const SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

export type Png = { width: number; height: number; bitDepth: number; colorType: number; interlace: number };

/** En-tête IHDR d'un PNG ; null si le fichier n'en est pas un. */
export function pngInfo(data: Buffer): Png | null {
  if (data.length < 33 || !data.subarray(0, 8).equals(SIGNATURE) || data.toString("latin1", 12, 16) !== "IHDR") return null;
  return {
    width: data.readUInt32BE(16),
    height: data.readUInt32BE(20),
    bitDepth: data[24],
    colorType: data[25],
    interlace: data[28],
  };
}

const CRC_TABLE = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function crc32(data: Buffer): number {
  let c = 0xffffffff;
  for (const byte of data) c = CRC_TABLE[(c ^ byte) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type: string, body: Buffer): Buffer {
  const head = Buffer.alloc(8);
  head.writeUInt32BE(body.length, 0);
  head.write(type, 4, "latin1");
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(Buffer.concat([head.subarray(4), body])), 0);
  return Buffer.concat([head, body, crc]);
}

function paeth(a: number, b: number, c: number): number {
  const p = a + b - c;
  const pa = Math.abs(p - a);
  const pb = Math.abs(p - b);
  const pc = Math.abs(p - c);
  return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
}

/** PNG RVBA 8 bits non entrelacé → PNG RVB 8 bits (alpha retiré, fond supposé opaque). */
export function toRgb(data: Buffer): Buffer {
  const info = pngInfo(data);
  if (!info || info.colorType !== 6 || info.bitDepth !== 8 || info.interlace !== 0) {
    throw new Error("conversion prévue pour un PNG RVBA 8 bits non entrelacé");
  }
  const idat: Buffer[] = [];
  for (let at = 8; at < data.length; ) {
    const length = data.readUInt32BE(at);
    const type = data.toString("latin1", at + 4, at + 8);
    if (type === "IDAT") idat.push(data.subarray(at + 8, at + 8 + length));
    at += 12 + length;
  }
  const raw = inflateSync(Buffer.concat(idat));
  const { width, height } = info;
  const stride = width * 4;
  const out = Buffer.alloc(height * (1 + width * 3));
  let previous = Buffer.alloc(stride);
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)];
    const line = Buffer.from(raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1)));
    for (let x = 0; x < stride; x++) {
      const a = x >= 4 ? line[x - 4] : 0;
      const b = previous[x];
      const c = x >= 4 ? previous[x - 4] : 0;
      const add = filter === 1 ? a : filter === 2 ? b : filter === 3 ? (a + b) >> 1 : filter === 4 ? paeth(a, b, c) : 0;
      line[x] = (line[x] + add) & 0xff;
    }
    const row = y * (1 + width * 3);
    for (let x = 0; x < width; x++) line.copy(out, row + 1 + x * 3, x * 4, x * 4 + 3);
    previous = line;
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  return Buffer.concat([SIGNATURE, chunk("IHDR", ihdr), chunk("IDAT", deflateSync(out)), chunk("IEND", Buffer.alloc(0))]);
}

/** Côtés entre 320 et 3840 px, le grand au plus le double du petit ; 9:16 d'au moins 1080 px de large. */
export function playFormat(width: number, height: number): { accepted: boolean; featured: boolean } {
  const short = Math.min(width, height);
  const long = Math.max(width, height);
  const accepted = short >= 320 && long <= 3840 && long <= 2 * short;
  return { accepted, featured: accepted && width >= 1080 && width * 16 === height * 9 };
}

/** Captures d'une langue : `<langue>-<écran>.png` (fichiers lus par l'appelant). */
export function checkCaptures(lang: string, captures: ReadonlyMap<string, Buffer>): Findings {
  const f = new Findings(`Captures (${lang})`);
  const missing = REQUIRED.filter((s) => !captures.has(s));
  if (missing.includes("6-vip")) {
    f.warn("pas de capture de l'abonnement VIP : sans clé RevenueCat, l'écran n'affiche pas les formules ; à refaire avec le build de test et un compte testeur");
  }
  const otherMissing = missing.filter((s) => s !== "6-vip");
  f.check(!otherMissing.length, otherMissing.length ? `captures manquantes : ${otherMissing.join(", ")}` : "les écrans prévus sont capturés");
  f.check(captures.size >= 2 && captures.size <= 8, `${captures.size} capture(s) : Google Play en demande de 2 à 8`);
  let featured = 0;
  for (const [screen, data] of captures) {
    const info = pngInfo(data);
    if (!info) {
      f.error(`${screen} : ce n'est pas un PNG`);
      continue;
    }
    const { accepted, featured: nine16 } = playFormat(info.width, info.height);
    if (nine16) featured++;
    f.check(
      accepted,
      `${screen} : ${info.width} × ${info.height}${accepted ? "" : " refusé par Google Play (le grand côté dépasse le double du petit) : adb shell wm size 1080x1920 avant les captures"}`,
    );
  }
  f.check(featured >= 4, `${featured} capture(s) au format 9:16 d'au moins 1080 px de large (4 au moins pour les mises en avant)`, "warning");
  return f;
}
