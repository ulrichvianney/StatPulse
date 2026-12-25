"""Téléchargement des statistiques joueurs par saison via API-Football (plan gratuit).

À lancer sur TON ordinateur (Python 3.9+) :

    python api_sports_fetch.py

La clé API est demandée au lancement (saisie masquée) ou lue dans la variable
d'environnement API_SPORTS_KEY. Elle n'est jamais écrite sur le disque ni affichée.

Ce que fait le script (version 3) :
1. pour chaque championnat et saison (2023-24 d'abord, puis 2022-23), récupère la
   liste des équipes (1 requête, ou rien si déjà en cache) ;
2. télécharge les statistiques de saison des joueurs ÉQUIPE PAR ÉQUIPE (le plan
   gratuit limite chaque recherche à 3 pages de 20 joueurs : un effectif y tient) ;
3. s'arrête tout seul avant d'épuiser le quota du jour : relance-le le lendemain,
   rien de ce qui est déjà téléchargé n'est redemandé ;
4. une réponse refusée par l'API n'est jamais enregistrée ; un refus arrête tout.

Compter environ 400 requêtes au total, soit 4 à 5 jours sur le plan gratuit.
À la fin de chaque session : api_sports_data.zip, à m'envoyer.
"""
import getpass
import http.client
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

BASE = os.environ.get("API_SPORTS_BASE", "https://v3.football.api-sports.io")
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "api_cache")
PAUSE = float(os.environ.get("API_SPORTS_PAUSE", "7"))  # secondes entre deux appels
RESERVE = 3

LEAGUES = {39: "Premier League", 140: "Liga", 135: "Serie A", 78: "Bundesliga", 61: "Ligue 1"}
SEASONS = [2023, 2022]  # 2023 = saison 2023-24
MAX_PAGE = 3            # limite du plan gratuit


class QuotaReached(Exception):
    pass


class PlanRefused(Exception):
    pass


def ssl_context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where()), "certifi"
    except ImportError:
        return ssl.create_default_context(), "système"


CTX, CTX_SOURCE = ssl_context()

SSL_HELP = """
Connexion sécurisée refusée par ton ordinateur ({detail}).
Liste de certificats utilisée : {source}.
  1. Vérifie la date et l'heure de Windows.
  2. python -m pip install --upgrade certifi
  3. Sinon : antivirus ou proxy d'entreprise ; essaie un autre réseau.
"""


NET_HELP = """
La connexion à API-Sports a été coupée 4 fois de suite. Ce n'est pas ta clé ni ton quota.
Causes probables, à vérifier dans cet ordre :
  1. Panne ou surcharge chez API-Sports : réessaie dans une heure
     (l'état du service est indiqué sur ton tableau de bord API-Sports).
  2. Réseau : VPN, Wi-Fi public ou réseau d'entreprise qui bloque la connexion ;
     essaie avec le partage de connexion de ton téléphone.
  3. Antivirus ou pare-feu : vérifie qu'il ne bloque pas Python.
Rien n'est perdu : ce qui est déjà téléchargé reste dans api_cache.
"""


class Client:
    def __init__(self, key):
        self.key, self.remaining, self.calls = key, None, 0

    def _path(self, endpoint, params):
        name = endpoint.strip("/").replace("/", "_")
        if params:
            name += "__" + "_".join(f"{k}-{params[k]}" for k in sorted(params))
        return os.path.join(CACHE, name[:200] + ".json")

    def _fetch(self, req):
        """Un appel HTTP, retenté jusqu'à 4 fois si la connexion est coupée."""
        waits = [10, 30, 60]
        for attempt in range(len(waits) + 1):
            try:
                with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
                    return json.loads(r.read().decode("utf-8")), r.headers.get("x-ratelimit-requests-remaining")
            except (ConnectionError, TimeoutError, http.client.HTTPException) as e:
                err = e
            except urllib.error.URLError as e:
                if isinstance(e.reason, ssl.SSLError) and not isinstance(e.reason, ssl.SSLEOFError):
                    raise
                if not isinstance(e.reason, (ConnectionError, TimeoutError, OSError)):
                    raise
                err = e
            if attempt < len(waits):
                print(f"  connexion coupée ({type(err).__name__}), nouvel essai dans {waits[attempt]} s...")
                time.sleep(waits[attempt])
        sys.exit(NET_HELP)

    def get(self, endpoint, params=None, use_cache=True, save=True):
        params = params or {}
        path = self._path(endpoint, params)
        if use_cache and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                body = json.load(f)
            if not body.get("errors"):
                return body
            os.remove(path)  # ancien refus enregistré par la version 1 : on l'efface
        if self.remaining is not None and self.remaining <= RESERVE:
            raise QuotaReached()
        url = f"{BASE}/{endpoint.strip('/')}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"x-apisports-key": self.key})
        if self.calls:
            time.sleep(PAUSE)
        try:
            body, rem = self._fetch(req)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise QuotaReached()
            raise
        except urllib.error.URLError as e:
            if isinstance(e.reason, ssl.SSLError):
                sys.exit(SSL_HELP.format(detail=getattr(e.reason, "verify_message", None) or e.reason,
                                         source=CTX_SOURCE))
            sys.exit(f"Impossible de joindre l'API ({e.reason}). Vérifie ta connexion internet.")
        self.calls += 1
        if rem is not None:
            self.remaining = int(rem)
        errors = body.get("errors")
        if errors:
            text = json.dumps(errors, ensure_ascii=False)
            low = text.lower()
            if ("request" in low and "limit" in low) or "rate" in low:
                raise QuotaReached()
            raise PlanRefused(text)  # jamais enregistré
        if save:
            os.makedirs(CACHE, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(body, f, ensure_ascii=False)
        return body


def main():
    key = os.environ.get("API_SPORTS_KEY") or getpass.getpass("Clé API-Sports (saisie masquée) : ").strip()
    if not key:
        sys.exit("Aucune clé fournie.")
    c = Client(key)
    try:
        status = c.get("status", use_cache=False, save=False)
    except PlanRefused as e:
        sys.exit("La clé est refusée : " + str(e))
    resp = status.get("response") or {}
    sub, req = resp.get("subscription", {}), resp.get("requests", {})
    print(f"Plan : {sub.get('plan')} · requêtes utilisées aujourd'hui : {req.get('current')}/{req.get('limit_day')}")
    if req.get("limit_day") is not None and req.get("current") is not None:
        c.remaining = int(req["limit_day"]) - int(req["current"])

    try:
        for s in SEASONS:
            for lid, name in LEAGUES.items():
                teams = c.get("teams", {"league": lid, "season": s})
                tids = sorted(t["team"]["id"] for t in teams.get("response", []))
                players = 0
                for tid in tids:
                    first = c.get("players", {"team": tid, "season": s, "page": 1})
                    total = min(int((first.get("paging") or {}).get("total") or 1), MAX_PAGE)
                    players += len(first.get("response", []))
                    for p in range(2, total + 1):
                        players += len(c.get("players", {"team": tid, "season": s, "page": p}).get("response", []))
                print(f"{name} {s}-{str(s + 1)[2:]} : {len(tids)} équipes, {players} joueurs"
                      + (f" · reste {c.remaining} requêtes" if c.remaining is not None else ""))
        print("\nTout est téléchargé.")
    except PlanRefused as e:
        print(f"\nL'API refuse cette requête avec ton plan : {e}\nArrêt. Envoie-moi ce message.")
    except QuotaReached:
        print("\nQuota du jour presque atteint : arrêt. Relance le script demain, il reprendra ici.")
    finally:
        n = 0
        if os.path.isdir(CACHE):
            with zipfile.ZipFile("api_sports_data.zip", "w", zipfile.ZIP_DEFLATED) as z:
                for fname in sorted(os.listdir(CACHE)):
                    if fname.startswith(("players__", "teams__")):
                        z.write(os.path.join(CACHE, fname), os.path.join("api_cache", fname))
                        n += 1
        print(f"{n} pages de statistiques joueurs dans api_sports_data.zip ({c.calls} requêtes cette session).")


if __name__ == "__main__":
    main()
