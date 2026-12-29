// @vitest-environment jsdom
// Drapeaux par pays (#97) : liste « * » + pays de lancement si LAUNCH_COUNTRIES est définie,
// champ libre si la liste est vide.
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useAdmin } from "@/stores/admin";
import AdminFlagsPage from "./page";

const launch = vi.hoisted(() => ({ countries: [] as string[] }));
vi.mock("@/lib/admin-api", () => ({
  adminApi: {
    GET: vi.fn(async (path: string) =>
      path === "/v1/admin/launch-countries"
        ? { data: launch.countries }
        : { data: [{ key: "official_lineups_available", country: "*", platform: "*", enabled: false, updated_at: null, reason: null }] },
    ),
    PUT: vi.fn(),
  },
  errorText: (_: unknown, fallback: string) => fallback,
}));

afterEach(() => {
  cleanup();
  act(() => useAdmin.setState({ me: null, locale: "fr" }));
});

const admin = { id: "a", email: "admin@example.org", role: "admin", csrf_token: "c", expires_at: "2026-12-29T12:00:00Z", idle_minutes: 30 } as const;

describe("pays d'un drapeau", () => {
  it("LAUNCH_COUNTRIES=CI,SN,CM : liste « * », CI, SN, CM", async () => {
    launch.countries = ["CI", "SN", "CM"];
    act(() => useAdmin.setState({ me: admin }));
    const { container } = render(<AdminFlagsPage />);
    const select = await vi.waitFor(() => {
      const el = container.querySelector<HTMLSelectElement>('select[name="flag-country"]');
      if (!el) throw new Error("liste absente");
      return el;
    });
    expect([...select.options].map((o) => o.value)).toEqual(["*", "CI", "SN", "CM"]);
    expect(container.querySelector('input[name="flag-country"]')).toBeNull();
  });

  it("liste vide : champ libre", async () => {
    launch.countries = [];
    act(() => useAdmin.setState({ me: admin }));
    const { container } = render(<AdminFlagsPage />);
    await vi.waitFor(() => expect(screen.getAllByText("official_lineups_available").length).toBeGreaterThan(0));
    expect(container.querySelector('input[name="flag-country"]')).not.toBeNull();
    expect(container.querySelector('select[name="flag-country"]')).toBeNull();
  });
});
