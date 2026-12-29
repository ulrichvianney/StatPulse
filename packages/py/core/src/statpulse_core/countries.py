"""Pays ISO 3166-1 alpha-2 et pays de lancement (`LAUNCH_COUNTRIES`).

`LAUNCH_COUNTRIES` liste, séparés par des virgules, les pays où l'app est ouverte
(ex. `CI,SN,CM`) ; vide, aucun pays n'est bloqué. La liste est validée au chargement de la
configuration : un code inconnu arrête l'API et le worker au démarrage plutôt que de bloquer en
silence des inscriptions.
"""

# Codes attribués de la norme ISO 3166-1 alpha-2 (249).
_ISO_CODES = """
    AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ
    BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
    CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ
    DE DJ DK DM DO DZ
    EC EE EG EH ER ES ET
    FI FJ FK FM FO FR
    GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY
    HK HM HN HR HT HU
    ID IE IL IM IN IO IQ IR IS IT
    JE JM JO JP
    KE KG KH KI KM KN KP KR KW KY KZ
    LA LB LC LI LK LR LS LT LU LV LY
    MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ
    NA NC NE NF NG NI NL NO NP NR NU NZ
    OM
    PA PE PF PG PH PK PL PM PN PR PS PT PW PY
    QA
    RE RO RS RU RW
    SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ
    TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ
    UA UG UM US UY UZ
    VA VC VE VG VI VN VU
    WF WS
    YE YT
    ZA ZM ZW
"""
ISO_3166_ALPHA2: frozenset[str] = frozenset(_ISO_CODES.split())


def parse_countries(raw: str) -> tuple[str, ...]:
    """`"ci, SN,CM"` -> `("CI", "SN", "CM")` : majuscules, sans doublon, dans l'ordre donné.

    Lève `ValueError` pour un code qui n'est pas un pays ISO 3166-1 alpha-2 attribué.
    """
    codes: list[str] = []
    invalid: list[str] = []
    for item in raw.split(","):
        code = item.strip().upper()
        if not code:
            continue
        if code not in ISO_3166_ALPHA2:
            invalid.append(item.strip())
        elif code not in codes:
            codes.append(code)
    if invalid:
        raise ValueError(
            "LAUNCH_COUNTRIES : codes ISO 3166-1 alpha-2 inconnus : " + ", ".join(invalid)
        )
    return tuple(codes)


def country_allowed(country: str, launch: tuple[str, ...]) -> bool:
    """Vrai si le pays est ouvert : liste vide (aucun pays bloqué) ou pays de la liste."""
    return not launch or country.upper() in launch
