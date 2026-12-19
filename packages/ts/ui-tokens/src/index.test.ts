import { describe, expect, it } from "vitest";
import { colors, spacing } from "./index";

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
});
