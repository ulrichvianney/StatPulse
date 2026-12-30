// Faux SDK RevenueCat (#124) : réservé à la variante development, mêmes erreurs que le SDK.
import type { PurchasesPackage } from "react-native-purchases";

import { standinSdk, standinUrl } from "./purchases-standin";

// variante calculée par app.config.ts, lue au moment de l'appel
const mockExtra: { variant?: string } = { variant: "development" };
jest.mock("./app-variant", () => ({ appVariant: () => mockExtra.variant }));

const pkg = { packageType: "MONTHLY", product: { identifier: "statpulse_vip_monthly", priceString: "4,99 €" } };

function reply(status: number, body: object) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) } as Response);
}

describe("faux SDK RevenueCat", () => {
  const fetchMock = jest.fn();
  beforeAll(() => {
    globalThis.fetch = fetchMock as unknown as typeof fetch;
  });
  beforeEach(() => {
    fetchMock.mockReset();
    mockExtra.variant = "development";
    process.env.EXPO_PUBLIC_PURCHASES_STANDIN_URL = "http://10.0.2.2:8092/";
  });

  it("n'existe qu'en variante development, avec une URL", () => {
    expect(standinUrl()).toBe("http://10.0.2.2:8092");
    mockExtra.variant = "preview";
    expect(standinUrl()).toBeUndefined();
    mockExtra.variant = "development";
    delete process.env.EXPO_PUBLIC_PURCHASES_STANDIN_URL;
    expect(standinUrl()).toBeUndefined();
  });

  it("achète et restaure pour le compte connecté", async () => {
    standinSdk.configure({ apiKey: "standin", appUserID: "u1" });
    fetchMock.mockReturnValueOnce(reply(200, { entitlements: { active: { vip: {} } } }));
    await standinSdk.purchasePackage(pkg as unknown as PurchasesPackage);
    expect(fetchMock).toHaveBeenLastCalledWith(
      "http://10.0.2.2:8092/v1/purchase",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ app_user_id: "u1", product_id: "statpulse_vip_monthly" }) }),
    );
    await standinSdk.logIn("u2");
    fetchMock.mockReturnValueOnce(reply(200, { entitlements: { active: {} } }));
    expect(await standinSdk.restorePurchases()).toEqual({ entitlements: { active: {} } });
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ app_user_id: "u2" });
  });

  it("rend les erreurs au format du SDK (annulation, attente, réseau)", async () => {
    standinSdk.configure({ apiKey: "standin", appUserID: "u1" });
    fetchMock.mockReturnValueOnce(reply(409, { code: "1", message: "annulé" }));
    await expect(standinSdk.purchasePackage(pkg as unknown as PurchasesPackage)).rejects.toMatchObject({ code: "1", userCancelled: true });
    fetchMock.mockReturnValueOnce(reply(409, { code: "20" }));
    await expect(standinSdk.purchasePackage(pkg as unknown as PurchasesPackage)).rejects.toMatchObject({ code: "20", userCancelled: false });
    fetchMock.mockRejectedValueOnce(new TypeError("Network request failed"));
    await expect(standinSdk.getOfferings()).rejects.toMatchObject({ code: "10" });
    await standinSdk.logOut();
    await expect(standinSdk.restorePurchases()).rejects.toMatchObject({ code: "2" });
  });
});
