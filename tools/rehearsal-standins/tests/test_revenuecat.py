"""Faux RevenueCat : store d'un téléphone de test et webhooks envoyés à l'API (#124)."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

import pytest

from rehearsal_standins.revenuecat import DAY_MS, Store, StoreError, offerings, serve


class Clock:
    def __init__(self) -> None:
        self.value = 1_800_000_000.0

    def __call__(self) -> float:
        return self.value


def _store() -> tuple[Store, list[dict[str, Any]], Clock]:
    sent: list[dict[str, Any]] = []
    clock = Clock()

    def deliver(body: dict[str, Any]) -> tuple[int, str]:
        sent.append(body["event"])
        return 200, "applied"

    return Store(deliver, clock=clock), sent, clock


def test_purchase_outcomes_follow_the_sdk_error_codes() -> None:
    store, sent, _ = _store()
    for outcome, code in (("cancelled", "1"), ("pending", "20"), ("error", "2")):
        store.set_next(outcome)
        with pytest.raises(StoreError) as err:
            store.purchase("u1", "statpulse_vip_monthly")
        assert err.value.code == code
    assert sent == []  # aucun webhook sans achat
    info = store.purchase("u1", "statpulse_vip_monthly")
    assert info["entitlements"]["active"]["vip"]["productIdentifier"] == "statpulse_vip_monthly"
    with pytest.raises(StoreError) as err:
        store.purchase("u1", "statpulse_vip_monthly")
    assert err.value.code == "6"  # déjà acheté
    store.purchase("u1", "statpulse_vip_annual")
    assert [e["type"] for e in sent] == ["INITIAL_PURCHASE", "PRODUCT_CHANGE"]
    assert sent[0]["environment"] == "SANDBOX" and sent[0]["entitlement_ids"] == ["vip"]
    assert len(sent[0]["id"]) == 36 and sent[0]["purchased_at_ms"] is not None
    # comme RevenueCat : product_id est l'ancien produit, new_product_id le nouveau
    assert sent[1]["product_id"] == "statpulse_vip_monthly"
    assert sent[1]["new_product_id"] == "statpulse_vip_annual"
    with pytest.raises(StoreError) as err:
        store.purchase("u1", "statpulse_vip_lifetime")
    assert err.value.code == "5"


def test_another_account_buying_on_the_same_store_gets_the_purchase_transferred() -> None:
    store, sent, _ = _store()
    store.purchase("u1", "statpulse_vip_monthly")
    store.purchase("u2", "statpulse_vip_annual")
    assert [e["type"] for e in sent] == ["INITIAL_PURCHASE", "TRANSFER", "PRODUCT_CHANGE"]
    assert sent[1]["transferred_from"] == ["u1"] and sent[1]["transferred_to"] == ["u2"]
    assert store.customer_info("u1") == {"entitlements": {"active": {}}}
    assert store.customer_info("u2")["entitlements"]["active"]
    with pytest.raises(StoreError) as err:  # même produit : transfert, puis « déjà acheté »
        store.purchase("u1", "statpulse_vip_annual")
    assert err.value.code == "6"
    assert sent[-1]["type"] == "TRANSFER" and sent[-1]["transferred_to"] == ["u1"]


def test_an_expired_subscription_sends_nothing_more() -> None:
    store, sent, _ = _store()
    store.purchase("u1", "statpulse_vip_monthly")
    store.act("expire")
    for action in ("cancel", "uncancel", "renew", "billing-issue", "expire", "refund"):
        with pytest.raises(StoreError):
            store.act(action)
    assert [e["type"] for e in sent] == ["INITIAL_PURCHASE", "EXPIRATION"]


def test_store_actions_send_the_matching_webhooks() -> None:
    store, sent, clock = _store()
    store.purchase("u1", "statpulse_vip_weekly")
    first_expiry = sent[0]["expiration_at_ms"]
    for action in ("cancel", "uncancel", "renew", "billing-issue", "expire"):
        store.act(action)
    assert [e["type"] for e in sent] == [
        "INITIAL_PURCHASE",
        "CANCELLATION",
        "UNCANCELLATION",
        "RENEWAL",
        "BILLING_ISSUE",
        "EXPIRATION",
    ]
    assert sent[1]["expiration_at_ms"] == first_expiry  # résilié : fin de période inchangée
    assert sent[3]["expiration_at_ms"] == first_expiry + 7 * DAY_MS
    assert sent[4]["expiration_at_ms"] == int(clock.value * 1000) + 3 * DAY_MS
    assert store.state()["active"] is False
    assert store.customer_info("u1") == {"entitlements": {"active": {}}}


def test_restore_moves_the_purchase_to_the_signed_in_account() -> None:
    store, sent, _ = _store()
    assert store.restore("u1") == {"entitlements": {"active": {}}}  # rien à restaurer
    store.purchase("u1", "statpulse_vip_monthly")
    assert store.restore("u1")["entitlements"]["active"]  # même compte : aucun transfert
    info = store.restore("u2")
    assert info["entitlements"]["active"]["vip"]["identifier"] == "vip"
    transfer = sent[-1]
    assert transfer["type"] == "TRANSFER"
    assert transfer["transferred_from"] == ["u1"] and transfer["transferred_to"] == ["u2"]
    assert store.customer_info("u1") == {"entitlements": {"active": {}}}


@pytest.fixture
def standin() -> Iterator[tuple[str, Store]]:
    store, _, _ = _store()
    httpd = serve(store, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", store
    httpd.shutdown()
    httpd.server_close()


def _call(url: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_http_routes_of_the_fake_sdk(standin: tuple[str, Store]) -> None:
    base, store = standin
    assert _call(f"{base}/v1/offerings") == (200, offerings())
    kinds = [p["packageType"] for p in offerings()["current"]["availablePackages"]]
    assert kinds == ["WEEKLY", "MONTHLY", "ANNUAL"]
    assert _call(f"{base}/__standin/next", {"outcome": "cancelled"})[0] == 200
    status, body = _call(
        f"{base}/v1/purchase", {"app_user_id": "u1", "product_id": "statpulse_vip_monthly"}
    )
    assert (status, body["code"]) == (409, "1")
    status, body = _call(
        f"{base}/v1/purchase", {"app_user_id": "u1", "product_id": "statpulse_vip_monthly"}
    )
    assert status == 200 and body["entitlements"]["active"]["vip"]
    assert _call(f"{base}/__standin/cancel", {})[0] == 200
    state = _call(f"{base}/__standin/state")[1]
    assert [d["type"] for d in state["deliveries"]] == ["INITIAL_PURCHASE", "CANCELLATION"]
    assert state["subscription"]["will_renew"] is False
    assert _call(f"{base}/__standin/inconnu", {}) == (
        409,
        {"code": "2", "message": "action inconnue : inconnu"},
    )
    assert _call(f"{base}/v1/restore", {})[0] == 404  # sans compte
    state = _call(f"{base}/__standin/reset", {})[1]
    assert state["subscription"] is None and state["deliveries"] == []
