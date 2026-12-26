import { setViewer, useViewerStore } from "@/stores/viewer";
import { queryClient, shouldPersist } from "./query";

const q = (queryKey: unknown[], status = "success") => ({ queryKey, state: { status } });

describe("cache hors ligne", () => {
  afterAll(() => queryClient.clear()); // minuteries de ramassage (24 h) : Jest doit pouvoir sortir

  it("ne garde que les lectures publiques, telles qu'un lecteur anonyme les voit", () => {
    expect(shouldPersist(q(["fixtures", "2025-01-15", "Europe/Paris", "anon"]))).toBe(true);
    expect(shouldPersist(q(["prediction", 7, "u1:vip"]))).toBe(false);
    expect(shouldPersist(q(["track-record"]))).toBe(true);
    expect(shouldPersist(q(["me"]))).toBe(false);
    expect(shouldPersist(q(["backtest"], "error"))).toBe(false);
  });

  it("changer de lecteur oublie le contenu masqué selon le lecteur", () => {
    queryClient.setQueryData(["prediction", 7, "anon"], { data: {} });
    queryClient.setQueryData(["track-record"], { data: {} });
    setViewer("u1:vip");
    expect(useViewerStore.getState().viewer).toBe("u1:vip");
    expect(queryClient.getQueryData(["prediction", 7, "anon"])).toBeUndefined();
    expect(queryClient.getQueryData(["track-record"])).toBeDefined();
  });
});
