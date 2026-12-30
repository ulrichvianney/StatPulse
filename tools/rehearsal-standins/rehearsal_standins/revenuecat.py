"""Faux RevenueCat pour la répétition et l'émulateur (#124) : le store d'un téléphone de test
(un compte Google Play ou Apple) et les webhooks que RevenueCat enverrait à l'API.

Jamais en production : l'app ne l'appelle qu'en variante `development`, avec
`EXPO_PUBLIC_PURCHASES_STANDIN_URL` (refusée ailleurs par `app.config.ts`).

Routes du faux SDK de l'app (`apps/mobile/src/lib/purchases-standin.ts`) :
- `GET /v1/offerings` : offre courante, formules hebdomadaire, mensuelle et annuelle ;
- `POST /v1/purchase` `{app_user_id, product_id}` : achat (webhook `INITIAL_PURCHASE`, ou
  `PRODUCT_CHANGE` si une autre formule est active) ; erreurs du SDK : `code` 1 (annulé par
  l'utilisateur), 6 (déjà acheté), 20 (paiement en attente), 2 (erreur du store) ;
- `POST /v1/restore` `{app_user_id}` : restauration ; l'abonnement actif du store passe à ce
  compte (webhook `TRANSFER`) s'il appartenait à un autre.

Routes de pilotage (tests, Maestro, démonstration) :
- `POST /__standin/next` `{outcome}` : issue du prochain achat (`ok`, `cancelled`, `pending`,
  `error`) ; `POST /__standin/reset` : store vide (nouveau téléphone) ;
- `POST /__standin/{cancel|uncancel|renew|billing-issue|expire|refund}` : ce que fait le
  store (résiliation dans les réglages du téléphone, renouvellement, impayé...) ;
- `GET /__standin/state` : abonnement et webhooks envoyés (statut rendu par l'API).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

log = logging.getLogger("rehearsal_standins.revenuecat")

DAY_MS = 86_400_000
ENTITLEMENT = "vip"
# formules de l'offre courante : type de package RevenueCat, produit, prix affiché, durée
PACKAGES = (
    ("WEEKLY", "statpulse_vip_weekly", "1,99 €", 7),
    ("MONTHLY", "statpulse_vip_monthly", "4,99 €", 30),
    ("ANNUAL", "statpulse_vip_annual", "39,99 €", 365),
)
DAYS = {product: days for _, product, _, days in PACKAGES}
OUTCOMES = {"ok", "cancelled", "pending", "error"}
GRACE_DAYS = 3

# (webhook, réponse) : code HTTP et statut rendu par l'API (applied, duplicate...), ou l'erreur
Deliver = Callable[[dict[str, Any]], tuple[int, str]]


class StoreError(Exception):
    """Erreur du SDK RevenueCat (`PURCHASES_ERROR_CODE`)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass
class Subscription:
    owner: str  # app_user_id (compte StatPulse) qui a l'achat
    product_id: str
    expires_ms: int
    purchased_ms: int
    will_renew: bool = True


@dataclass
class Delivery:
    type: str
    app_user_id: str
    http_status: int
    api_status: str


@dataclass
class Store:
    deliver: Deliver
    environment: str = "SANDBOX"
    clock: Callable[[], float] = time.time
    subscription: Subscription | None = None
    next_outcome: str = "ok"
    deliveries: list[Delivery] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def _now_ms(self) -> int:
        return int(self.clock() * 1000)

    def _active(self) -> Subscription | None:
        sub = self.subscription
        return sub if sub is not None and sub.expires_ms > self._now_ms() else None

    def _send(self, kind: str, user: str, expires_ms: int | None, **extra: Any) -> None:
        sub = self.subscription
        event = {
            "id": str(uuid.uuid4()),
            "type": kind,
            "app_user_id": user,
            "original_app_user_id": user,
            "aliases": [user],
            "entitlement_ids": [ENTITLEMENT],
            "product_id": sub.product_id if sub else None,
            "purchased_at_ms": sub.purchased_ms if sub else None,
            "period_type": "NORMAL",
            "store": "PLAY_STORE",
            "environment": self.environment,
            "event_timestamp_ms": self._now_ms(),
            "expiration_at_ms": expires_ms,
            **extra,
        }
        status, api_status = self.deliver({"api_version": "1.0", "event": event})
        self.deliveries.append(Delivery(kind, user, status, api_status))
        log.info("webhook %s pour %s : HTTP %s %s", kind, user, status, api_status)

    def customer_info(self, user: str) -> dict[str, Any]:
        sub = self._active()
        active: dict[str, Any] = {}
        if sub is not None and sub.owner == user:
            active[ENTITLEMENT] = {
                "identifier": ENTITLEMENT,
                "productIdentifier": sub.product_id,
                "expirationDateMillis": sub.expires_ms,
                "willRenew": sub.will_renew,
            }
        return {"entitlements": {"active": active}}

    # -------------------------------------------------------------- ce que fait l'app

    def purchase(self, user: str, product_id: str) -> dict[str, Any]:
        if product_id not in DAYS:  # PRODUCT_NOT_AVAILABLE_FOR_PURCHASE du SDK
            raise StoreError("5", f"produit inconnu : {product_id}")
        with self.lock:
            outcome, self.next_outcome = self.next_outcome, "ok"
            if outcome == "cancelled":
                raise StoreError("1", "achat annulé par l'utilisateur")
            if outcome == "pending":
                raise StoreError("20", "paiement en attente")
            if outcome == "error":
                raise StoreError("2", "erreur du store")
            current = self._active()
            if current is not None and current.owner != user:
                # même compte du store, autre compte StatPulse : RevenueCat transfère d'abord
                # l'achat (comportement par défaut « transfer to new App User ID »)
                self._transfer(current, user)
            if current is not None and current.product_id == product_id:
                raise StoreError("6", "déjà acheté sur ce compte du store")
            now = self._now_ms()
            expires = now + DAYS[product_id] * DAY_MS
            self.subscription = Subscription(user, product_id, expires, now)
            if current is None:
                self._send("INITIAL_PURCHASE", user, expires)
            else:  # chez RevenueCat, product_id est l'ancien produit, new_product_id le nouveau
                self._send(
                    "PRODUCT_CHANGE",
                    user,
                    expires,
                    product_id=current.product_id,
                    new_product_id=product_id,
                )
            return self.customer_info(user)

    def _transfer(self, sub: Subscription, user: str) -> None:
        previous, sub.owner = sub.owner, user
        self._send(
            "TRANSFER",
            user,
            None,
            transferred_from=[previous],
            transferred_to=[user],
            entitlement_ids=None,
            product_id=None,
        )

    def restore(self, user: str) -> dict[str, Any]:
        with self.lock:
            sub = self._active()
            if sub is not None and sub.owner != user:
                self._transfer(sub, user)
            return self.customer_info(user)

    # -------------------------------------------------------------- ce que fait le store

    def act(self, action: str) -> None:
        with self.lock:
            sub = self._active()
            if sub is None:  # expiré : le store n'envoie plus rien pour cet abonnement
                raise StoreError("2", "aucun abonnement actif sur ce compte du store")
            now = self._now_ms()
            if action == "cancel":  # résilié : le droit reste jusqu'à la fin de la période
                sub.will_renew = False
                self._send("CANCELLATION", sub.owner, sub.expires_ms, cancel_reason="UNSUBSCRIBE")
            elif action == "uncancel":
                sub.will_renew = True
                self._send("UNCANCELLATION", sub.owner, sub.expires_ms)
            elif action == "renew":
                sub.expires_ms = max(sub.expires_ms, now) + DAYS[sub.product_id] * DAY_MS
                sub.will_renew = True
                self._send("RENEWAL", sub.owner, sub.expires_ms)
            elif action == "billing-issue":  # période de grâce
                sub.expires_ms = now + GRACE_DAYS * DAY_MS
                self._send(
                    "BILLING_ISSUE",
                    sub.owner,
                    sub.expires_ms,
                    grace_period_expiration_at_ms=sub.expires_ms,
                )
            elif action == "expire":
                sub.expires_ms = now
                self._send("EXPIRATION", sub.owner, now, expiration_reason="UNSUBSCRIBE")
            elif action == "refund":
                sub.expires_ms = now
                self._send("CANCELLATION", sub.owner, now, cancel_reason="CUSTOMER_SUPPORT")
            else:
                raise StoreError("2", f"action inconnue : {action}")

    def reset(self) -> None:
        with self.lock:
            self.subscription, self.next_outcome = None, "ok"
            self.deliveries.clear()

    def set_next(self, outcome: str) -> None:
        if outcome not in OUTCOMES:
            raise StoreError("2", f"issue inconnue : {outcome}")
        with self.lock:
            self.next_outcome = outcome

    def state(self) -> dict[str, Any]:
        with self.lock:
            sub = self.subscription
            return {
                "subscription": asdict(sub) if sub else None,
                "active": self._active() is not None,
                "next_outcome": self.next_outcome,
                "deliveries": [asdict(d) for d in self.deliveries],
            }


def offerings() -> dict[str, Any]:
    packages = [
        {
            "identifier": f"$rc_{kind.lower()}",
            "packageType": kind,
            "product": {"identifier": product, "priceString": price},
        }
        for kind, product, price, _ in PACKAGES
    ]
    return {"current": {"identifier": "default", "availablePackages": packages}}


def http_deliver(url: str, authorization: str) -> Deliver:
    """Webhook envoyé comme RevenueCat : JSON, en-tête `Authorization` configuré."""

    def deliver(body: dict[str, Any]) -> tuple[int, str]:
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": authorization},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
                return response.status, str(json.loads(response.read() or b"{}").get("status"))
        except urllib.error.HTTPError as exc:
            return exc.code, "refusé"
        except (urllib.error.URLError, OSError) as exc:
            return 0, f"injoignable ({type(exc).__name__})"

    return deliver


def make_handler(store: Store) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "revenuecat-standin"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _json(self, status: int, data: object) -> None:
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, 10_000)) if length else b""
            try:
                data = json.loads(raw or b"{}")
            except ValueError:
                return {}
            return data if isinstance(data, dict) else {}

        def do_GET(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/v1/offerings":
                self._json(200, offerings())
            elif path == "/__standin/state":
                self._json(200, store.state())
            else:
                self._json(404, {"error": "inconnu"})

        def do_POST(self) -> None:  # noqa: N802
            path = urlsplit(self.path).path
            body = self._body()
            user = str(body.get("app_user_id") or "")
            try:
                if path == "/v1/purchase" and user:
                    self._json(200, store.purchase(user, str(body.get("product_id") or "")))
                elif path == "/v1/restore" and user:
                    self._json(200, store.restore(user))
                elif path == "/__standin/reset":
                    store.reset()
                    self._json(200, store.state())
                elif path == "/__standin/next":
                    store.set_next(str(body.get("outcome") or ""))
                    self._json(200, store.state())
                elif path.startswith("/__standin/"):
                    store.act(path.removeprefix("/__standin/"))
                    self._json(200, store.state())
                else:
                    self._json(404, {"error": "inconnu"})
            except StoreError as exc:
                self._json(409, {"code": exc.code, "message": exc.message})

    return Handler


def serve(store: Store, host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(store))
    server.daemon_threads = True
    return server
