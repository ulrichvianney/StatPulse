// Achats : erreurs RevenueCat traduites sans affirmation fausse, SDK configuré une seule fois.
import Purchases from "react-native-purchases";
import type { Plan } from "./purchases";

const plan = { type: "MONTHLY", pkg: {}, price: "4,99 €" } as unknown as Plan;

// droits relus sur le serveur : seule source de vérité pour le VIP (règle 4)
const mockReloadMe = jest.fn();
jest.mock("./session", () => ({ reloadMe: () => mockReloadMe(), useSessionStore: jest.fn() }));

describe("achats", () => {
  // clé publique simulée, lue au chargement du module
  let mod: typeof import("./purchases");
  beforeAll(() => {
    process.env.EXPO_PUBLIC_REVENUECAT_ANDROID_KEY = "goog_public_test";
    process.env.EXPO_PUBLIC_REVENUECAT_IOS_KEY = "appl_public_test";
    jest.isolateModules(() => {
      // eslint-disable-next-line @typescript-eslint/no-require-imports -- module rechargé après la clé simulée
      mod = require("./purchases");
    });
  });

  it("annulation et paiement différé ne sont pas des erreurs", async () => {
    jest.mocked(Purchases.purchasePackage).mockRejectedValueOnce({ code: "1", userCancelled: true });
    expect(await mod.purchase(plan)).toBe("cancelled");
    jest.mocked(Purchases.purchasePackage).mockRejectedValueOnce({ code: "20", userCancelled: false });
    expect(await mod.purchase(plan)).toBe("pending");
    jest.mocked(Purchases.purchasePackage).mockRejectedValueOnce({ code: "2", userCancelled: false });
    expect(await mod.purchase(plan)).toBe("error");
  });

  it("configure le SDK une seule fois, puis change d'utilisateur par logIn / logOut", async () => {
    jest.mocked(Purchases.configure).mockClear();
    await mod.ensureConfigured("u1");
    await mod.ensureConfigured("u1");
    await mod.resetPurchasesUser();
    await mod.ensureConfigured("u2");
    expect(Purchases.configure).toHaveBeenCalledTimes(1);
    expect(Purchases.logOut).toHaveBeenCalledTimes(1);
    expect(Purchases.logIn).toHaveBeenCalledWith("u2");
  });

  it("restauration : VIP seulement si le serveur le dit, sinon en attente ou rien", async () => {
    // pas d'attente réelle entre deux relectures du compte
    const wait = jest.spyOn(globalThis, "setTimeout").mockImplementation(((fn: () => void) => {
      fn();
      return 0;
    }) as unknown as typeof setTimeout);
    const restorePurchases = jest.mocked(Purchases.restorePurchases);
    const found = { entitlements: { active: { vip: {} } } } as never;
    try {
      // le store a trouvé l'achat et le serveur a déjà le webhook
      restorePurchases.mockResolvedValueOnce(found);
      mockReloadMe.mockResolvedValue({ vip: true });
      expect(await mod.restore()).toBe("vip");
      // le store a trouvé l'achat, le webhook n'est pas encore arrivé : pas de VIP affiché
      restorePurchases.mockResolvedValueOnce(found);
      mockReloadMe.mockResolvedValue({ vip: false });
      expect(await mod.restore()).toBe("pending");
      // rien dans le store
      restorePurchases.mockResolvedValueOnce({ entitlements: { active: {} } } as never);
      expect(await mod.restore()).toBe("none");
      // store injoignable
      restorePurchases.mockRejectedValueOnce({ code: "2" });
      expect(await mod.restore()).toBe("error");
    } finally {
      wait.mockRestore();
    }
  });
});
