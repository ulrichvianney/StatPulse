"""Erreurs des fournisseurs de données."""


class ProviderError(Exception):
    """Erreur générique d'un fournisseur (réponse invalide, HTTP inattendu...)."""


class QuotaExceeded(ProviderError):
    """Quota du jour atteint ou réserve entamée : aucun appel n'est fait ou ne peut aboutir."""


class RateLimited(ProviderError):
    """Limite par minute atteinte : réessayer plus tard (le quota du jour n'est pas épuisé)."""


class PlanLimitError(ProviderError):
    """Requête indisponible avec le plan configuré (refusée avant tout appel réseau)."""


class NetworkFailure(ProviderError):
    """Connexion coupée de façon répétée, même après les nouvelles tentatives."""


class ApiSportsError(ProviderError):
    """Réponse HTTP 200 dont le champ `errors` n'est pas vide."""

    def __init__(self, errors: object) -> None:
        super().__init__(f"API-Sports a renvoyé des erreurs : {errors}")
        self.errors = errors
