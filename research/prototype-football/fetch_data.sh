#!/usr/bin/env bash
# Télécharge les données historiques du prototype dans ./raw
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p raw/domestic raw/euro
B=https://raw.githubusercontent.com/huhao930422-debug/football-odds-mirror/main/data
for l in premier-league la-liga serie-a bundesliga ligue-1; do
  for s in 1516 1617 1718 1819 1920 2021 2122 2223 2324 2425 2526; do
    curl -s -f -o raw/domestic/${l}_$s.csv $B/$l/season-$s.csv || echo "absent : $l $s"
  done
done
O=https://raw.githubusercontent.com/openfootball/champions-league/master
for s in 2019-20 2020-21 2021-22 2022-23 2023-24 2024-25 2025-26; do
  for f in cl el; do
    curl -s -f -o raw/euro/${s}_$f.txt $O/$s/$f.txt || echo "absent : $s $f"
  done
done
