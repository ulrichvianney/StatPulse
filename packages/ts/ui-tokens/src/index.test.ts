import { describe, expect, it } from "vitest";
import { colors, spacing, touchTarget } from "./index";

/** Contraste WCAG 2.1 entre deux couleurs hexadécimales. */
export function contrast(a: string, b: string): number {
  const channel = (hex: string, i: number) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const lum = (hex: string) =>
    0.2126 * channel(hex, 1) + 0.7152 * channel(hex, 3) + 0.0722 * channel(hex, 5);
  const hi = Math.max(lum(a), lum(b));
  const lo = Math.min(lum(a), lum(b));
  return (hi + 0.05) / (lo + 0.05);
}

describe("ui-tokens", () => {
  it("expose des couleurs hexadécimales valides", () => {
    for (const value of Object.values(colors)) {
      expect(value).toMatch(/^#[0-9a-f]{6}$/i);
    }
  });

  it("a des espacements croissants", () => {
    const values = Object.values(spacing);
    expect([...values].sort((a, b) => a - b)).toEqual(values);
  });

  it("garde un contraste AA (4,5) pour tout texte, sur le fond et sur les cartes", () => {
    const texts = [
      colors.foreground,
      colors.soft,
      colors.muted,
      colors.faint,
      colors.primary,
      colors.negative,
      colors.warning,
      colors.danger,
    ];
    for (const text of texts) {
      for (const bg of [colors.background, colors.surface, colors.nav]) {
        expect(contrast(text, bg)).toBeGreaterThanOrEqual(4.5);
      }
    }
    expect(contrast(colors.onPrimary, colors.primary)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(colors.primary, colors.primarySoft)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(colors.soft, colors.raised)).toBeGreaterThanOrEqual(4.5);
  });

  it("impose des zones tactiles d'au moins 44", () => {
    expect(touchTarget).toBeGreaterThanOrEqual(44);
  });
});
