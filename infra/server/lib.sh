# shellcheck shell=bash
# Fonctions communes des scripts du serveur (sourcé par backup.sh, restore.sh, deploy.sh,
# compose.sh).

# load_env FICHIER : exporte les variables d'un fichier NOM=valeur sans jamais l'exécuter
# (.env, backup.env, release.env). Mêmes règles que les fichiers d'environnement de Docker
# Compose pour les cas utiles ici :
#   - lignes vides et commentaires (#) ignorés ;
#   - valeur entre guillemets doubles ou simples : prise telle quelle, guillemets retirés (un
#     commentaire « # » peut suivre) ; guillemets échappés ou non fermés : ligne refusée ;
#   - valeur sans guillemets : espaces de début et de fin retirés, commentaire « # » précédé
#     d'une espace retiré ; les espaces intérieures sont gardées (BACKUP_AGE_RECIPIENTS=a b).
# Une ligne invalide arrête la lecture (code 1) ; les variables déjà lues restent exportées.
load_env() {
  local file=$1 line key value n=0
  [[ -r "$file" ]] || { echo "$file : fichier illisible" >&2; return 1; }
  while IFS= read -r line || [[ -n "$line" ]]; do
    n=$((n + 1))
    line="${line%$'\r'}"
    [[ "$line" =~ ^[[:space:]]*(#|$) ]] && continue
    if ! [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=(.*)$ ]]; then
      echo "$file, ligne $n : attendu NOM=valeur" >&2
      return 1
    fi
    key="${BASH_REMATCH[2]}" value="${BASH_REMATCH[3]}"
    value="${value#"${value%%[![:space:]]*}"}" # espaces de début
    if [[ "$value" =~ ^\"([^\"]*)\"[[:space:]]*(#.*)?$ || "$value" =~ ^\'([^\']*)\'[[:space:]]*(#.*)?$ ]]; then
      value="${BASH_REMATCH[1]}"
    elif [[ "$value" == [\"\']* ]]; then
      echo "$file, ligne $n : guillemets échappés ou non fermés (non pris en charge)" >&2
      return 1
    else
      value="${value%%[[:space:]]#*}"            # commentaire de fin de ligne
      value="${value%"${value##*[![:space:]]}"}" # espaces de fin
    fi
    export "$key=$value"
  done <"$file"
}

# ledger_loss SEQ_PROD JOUR_PROD SEQ_SAUVEGARDE JOUR_SAUVEGARDE (jour : AAAA-MM-JJ, ou « - »
# si aucun jour scellé) : vrai, et affiche le nombre de lignes, si la production a des lignes
# de journal ou des jours scellés absents de la sauvegarde (restore.sh --replace-production).
ledger_loss() {
  local prod_seq=$1 prod_day=$2 saved_seq=$3 saved_day=$4
  if ((prod_seq > saved_seq)) || [[ "$prod_day" != "-" && ("$saved_day" == "-" || "$prod_day" > "$saved_day") ]]; then
    echo $((prod_seq > saved_seq ? prod_seq - saved_seq : 0))
    return 0
  fi
  return 1
}

# deploy_lock RACINE : prend le verrou des déploiements (RACINE/.deploy.lock) sur le
# descripteur 9 ; faux s'il est tenu ailleurs. Lancé par la commande imposée (ssh-gate.sh),
# deploy.sh hérite du descripteur 9, qui tient déjà le verrou : il est gardé tel quel (le
# rouvrir relâcherait le verrou un instant, fichiers de la nouvelle version déjà en place).
deploy_lock() {
  [[ "/proc/$$/fd/9" -ef "$1/.deploy.lock" ]] || exec 9>"$1/.deploy.lock"
  flock -n 9
}
