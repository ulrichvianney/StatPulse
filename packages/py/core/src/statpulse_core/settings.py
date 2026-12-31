"""Configuration de l'application, lue depuis l'environnement (pydantic-settings).

Aucun secret n'a de valeur par défaut : ils viennent de l'environnement ou du
fichier `.env` local, jamais du dépôt.
"""

from datetime import datetime
from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from statpulse_core.clock import PilotedClock, parse_piloted
from statpulse_core.countries import parse_countries


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    app_env: str = "local"
    database_url: str | None = None
    redis_url: str | None = None
    jwt_secret: SecretStr | None = None
    api_sports_key: SecretStr | None = None
    revenuecat_webhook_secret: SecretStr | None = None
    # API-Sports : plan (« free » ou « pro »), limite du jour (sinon lue via /status)
    # et part de la limite gardée en réserve (le client refuse d'appeler en dessous).
    api_sports_plan: str = "free"
    api_sports_daily_limit: int | None = None
    provider_quota_reserve: float = 0.05
    # Hôtes d'API-Sports (API et images) : les vrais si vides. Seule une répétition locale les
    # pointe ailleurs, sur le simulateur du plan Pro (tools/mock-api-sports) ; jamais en production.
    api_sports_base_url: str | None = None
    api_sports_media_url: str | None = None
    # Répétition générale sur le poste (docs/exploitation/repetition.md) : seule exception qui
    # autorise, en mode production, des hôtes de fournisseur remplacés. Jamais sur le serveur.
    statpulse_rehearsal: bool = False
    # Heure de production pilotée (statpulse_core.clock.PilotedClock), pour rejouer une journée
    # en accéléré pendant la répétition : `HEURE_SIMULÉE,INSTANT_RÉEL[,VITESSE]`. Refusée sans
    # STATPULSE_REHEARSAL=true et en mode démo (qui a sa propre horloge).
    statpulse_rehearsal_clock: str | None = None
    # Mode d'exécution : `normal`, `demo` (statpulse_core.clock et docs/adr/0006 : heure
    # simulée, chaîne de journal séparée dans le schéma PostgreSQL `demo`) ou `production`
    # (docs/adr/0015) : lu comme `normal` (chaîne de production) avec `statpulse_production`,
    # qui interdit tout usage de la démo sur ce serveur.
    statpulse_mode: Literal["normal", "demo"] = "normal"
    # Version en service (tag déployé, ex. v0.2.0), donnée par /health. Sur le serveur,
    # compose.prod.yml la prend dans release.env (IMAGE_TAG) ; vide ailleurs : la version du
    # paquet de l'API.
    statpulse_version: str | None = None
    statpulse_production: bool = False
    # Pile du serveur (compose.prod.yml, docs/adr/0020) : vrai en production comme en démo sur le
    # VPS. La base porte alors son rôle (`server_role`), vérifié au démarrage de l'API et du
    # worker : une pile démo refuse la base de production, et inversement.
    statpulse_server: bool = False
    statpulse_demo_start: datetime | None = None  # ex. 2025-01-15T08:00:00Z
    statpulse_demo_speed: float = 0.0  # 24 = 1 jour simulé par heure réelle ; 0 = manuel
    # API publique : requêtes par minute et par client (IP, puis compte à l'étape 2), durée
    # du cache des réponses, et confiance dans X-Forwarded-For (derrière Caddy uniquement).
    api_rate_limit_per_minute: int = 120
    # Logos des équipes (`/v1/teams/{id}/logo`) : compteur à part, une liste de matchs en
    # affiche des dizaines d'un coup (puis l'app les garde en cache).
    api_media_rate_limit_per_minute: int = 600
    api_cache_ttl_seconds: int = 30
    api_trust_proxy: bool = False
    # Worker planifié (docs/adr/0009) : Celery Beat désactivé par défaut ; réentraînement
    # hebdomadaire préparé mais désactivé (règle 6).
    statpulse_beat_enabled: bool = False
    statpulse_retrain_enabled: bool = False
    # Publication externe des hashes quotidiens (docs/adr/0010) : dépôt public
    # « propriétaire/statpulse-ledger », jeton à portée minimale (Contents: write, ce dépôt seul).
    ledger_publish_repo: str = ""
    ledger_publish_branch: str = "main"
    ledger_publish_token: SecretStr | None = None
    # API GitHub (vide : https://api.github.com). Seule la répétition locale la remplace, par un
    # faux GitHub qui écrit dans un dépôt Git local (tools/rehearsal-standins).
    ledger_publish_api_url: str | None = None
    # Notifications (docs/adr/0011) : envoi Expo Push par le worker, désactivé par défaut
    notifications_enabled: bool = False
    expo_access_token: SecretStr | None = None  # facultatif (« enhanced push security »)
    # Comptes (docs/adr/0008) : jetons d'accès courts signés avec JWT_SECRET, jetons de
    # rafraîchissement révocables ; identifiants d'app acceptés pour Apple et Google (séparés
    # par des virgules : bundle id iOS, client id OAuth) ; droit RevenueCat qui donne le VIP.
    jwt_access_minutes: int = 15
    jwt_refresh_days: int = 30
    auth_rate_limit_per_minute: int = 10
    apple_client_ids: str = ""
    google_client_ids: str = ""
    # Révocation Sign in with Apple à la suppression du compte (exigence d'Apple) : clé « Sign in
    # with Apple » du compte Apple Developer (identifiant d'équipe, identifiant de la clé, contenu
    # du fichier .p8, sur une ligne ou en PEM). Sans elle, la connexion marche, sans révocation.
    # `apple_auth_url` : hôte remplacé pour la répétition seulement (garde ci-dessous).
    apple_team_id: str = ""
    apple_key_id: str = ""
    apple_signin_private_key: SecretStr | None = None
    apple_auth_url: str | None = None
    revenuecat_vip_entitlement: str = "vip"
    # E-mails transactionnels (docs/adr/0014) : SMTP générique (Brevo, Resend, Postmark…).
    # Sans SMTP_HOST, aucun e-mail ne part (journalisé, sans l'adresse). `site_url` : adresse
    # publique du site, pour les liens envoyés. `email_hash_key` : clé HMAC des empreintes
    # d'adresse des comptes Apple/Google (32 caractères au moins ; sans elle, pas d'empreinte).
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: SecretStr | None = None
    smtp_starttls: bool = True
    email_from: str = ""
    site_url: str = ""
    email_hash_key: SecretStr | None = None
    email_link_minutes: int = 60
    # Avis de l'app (docs/adr/0017) : supprimés, capture comprise, N mois après réception
    # (tâche `statpulse.purge_feedback` du worker, chaque nuit).
    feedback_retention_months: int = Field(default=12, ge=1, le=120)
    # Back-office (docs/adr/0013) : clé de chiffrement des secrets TOTP (32 caractères
    # minimum ; sans elle, /v1/admin répond 503), sessions courtes (inactivité, durée
    # maximale), essais de connexion par minute et IP, verrouillage du compte après N échecs,
    # liste facultative d'adresses ou de réseaux autorisés (CIDR, séparés par des virgules),
    # cookie `Secure` (à désactiver seulement en local, en http).
    admin_secret_key: SecretStr | None = None
    admin_session_idle_minutes: int = 30
    admin_session_max_hours: int = 8
    admin_login_rate_limit_per_minute: int = 5
    admin_max_failed_logins: int = 5
    admin_lock_minutes: int = 15
    admin_ip_allowlist: str = ""
    admin_cookie_secure: bool = True
    # Secret partagé avec le serveur du site (relais /admin/api) : il signe l'adresse du
    # visiteur transmise à l'API (`X-Admin-Client-IP`). Sans lui, l'API voit l'adresse du
    # serveur du site pour tous les administrateurs (liste d'IP et limites par IP inopérantes).
    admin_relay_secret: SecretStr | None = None
    # Surveillance (docs/adr/0015) : tâche `statpulse.watchdog` du worker, toutes les 5 min.
    # Alertes par e-mail (SMTP ci-dessus) et Telegram (bot et conversation), répétées au plus
    # toutes les `alert_repeat_hours` tant que le problème dure. Battement de cœur vers un
    # service externe (Healthchecks.io ou compatible : l'URL contient un jeton, c'est un
    # secret) : sans battement, ce service alerte lui-même (worker ou serveur arrêté).
    alert_email_to: str = ""
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str = ""
    monitor_heartbeat_url: SecretStr | None = None
    alert_quota_threshold: float = 0.8
    alert_disk_threshold: float = 0.8
    alert_disk_path: str = "/"
    alert_repeat_hours: int = 6
    # Pays où l'app est ouverte (statpulse_core.countries) : codes ISO 3166-1 alpha-2 séparés par
    # des virgules, ex. `CI,SN,CM` ; vide = aucun pays bloqué. Inscription, drapeaux par pays et
    # pages légales s'alignent sur cette liste.
    launch_countries: str = ""

    @property
    def launch_country_list(self) -> tuple[str, ...]:
        return parse_countries(self.launch_countries)

    @field_validator("api_sports_base_url", "api_sports_media_url", "ledger_publish_api_url")
    @classmethod
    def _http_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")) or "@" in value or "?" in value:
            raise ValueError("adresse http(s) sans identifiants ni paramètres attendue")
        return value

    @property
    def piloted_clock(self) -> PilotedClock | None:
        if not self.statpulse_rehearsal_clock:
            return None
        return parse_piloted(self.statpulse_rehearsal_clock)

    @field_validator("statpulse_rehearsal_clock")
    @classmethod
    def _valid_piloted_clock(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parse_piloted(value)  # validé au démarrage
        return value.strip()

    @field_validator("launch_countries")
    @classmethod
    def _valid_launch_countries(cls, value: str) -> str:
        return ",".join(parse_countries(value))  # validé au démarrage, forme normalisée

    @model_validator(mode="before")
    @classmethod
    def _production_mode(cls, data: Any) -> Any:
        """`STATPULSE_MODE=production` : chaîne normale, démo interdite."""
        if isinstance(data, dict):
            mode = str(data.get("statpulse_mode") or "").strip().lower()
            if mode == "production":
                return {
                    **data,
                    "statpulse_mode": "normal",
                    "statpulse_production": True,
                    "statpulse_server": True,
                }
        return data

    @property
    def server_role(self) -> Literal["production", "demo"] | None:
        """Rôle de la pile du serveur (`None` hors serveur : poste, tests, répétition e2e)."""
        if self.statpulse_production:
            return "production"
        if self.statpulse_server and self.statpulse_mode == "demo":
            return "demo"
        return None

    @model_validator(mode="after")
    def _no_demo_in_production(self) -> "Settings":
        if self.statpulse_production and self.statpulse_mode == "demo":
            raise ValueError("STATPULSE_PRODUCTION et le mode démo sont incompatibles")
        return self

    @model_validator(mode="after")
    def _server_is_production_or_demo(self) -> "Settings":
        """Sur le serveur, le mode est choisi explicitement (`STATPULSE_SERVER_MODE` du .env) :
        démo ou production, jamais le mode normal du poste. En démo, les achats restent en test :
        `APP_ENV=production` ignorerait les achats de bac à sable (docs/adr/0015)."""
        if self.statpulse_server and self.server_role is None:
            raise ValueError("STATPULSE_SERVER : STATPULSE_MODE doit valoir demo ou production")
        if self.server_role == "demo" and self.app_env.strip().lower() == "production":
            raise ValueError("APP_ENV=production est interdit sur le serveur de démonstration")
        return self

    @model_validator(mode="after")
    def _provider_hosts_only_in_rehearsal(self) -> "Settings":
        """Sur le serveur (production ou démo), la clé API-Sports ne part que vers les vrais
        hôtes : un hôte remplacé (simulateur) n'est accepté que pour la répétition locale,
        déclarée explicitement."""
        replaced = (
            self.api_sports_base_url
            or self.api_sports_media_url
            or self.ledger_publish_api_url
            or self.apple_auth_url
        )
        if self.statpulse_server and replaced and not self.statpulse_rehearsal:
            raise ValueError(
                "API_SPORTS_BASE_URL, API_SPORTS_MEDIA_URL, LEDGER_PUBLISH_API_URL et"
                " APPLE_AUTH_URL sont interdits en production (répétition locale seulement,"
                " avec STATPULSE_REHEARSAL=true)"
            )
        return self

    @model_validator(mode="after")
    def _piloted_clock_only_in_rehearsal(self) -> "Settings":
        if self.statpulse_rehearsal_clock and not self.statpulse_rehearsal:
            raise ValueError(
                "STATPULSE_REHEARSAL_CLOCK est réservée à la répétition locale"
                " (STATPULSE_REHEARSAL=true)"
            )
        if self.statpulse_rehearsal_clock and self.statpulse_mode == "demo":
            raise ValueError("STATPULSE_REHEARSAL_CLOCK et le mode démo sont incompatibles")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
