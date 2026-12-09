#!/usr/bin/env bash
# Descarga el recorte de San Martín, Junín y Rivadavia para usar el mapa sin internet.
# Lo corre GitHub (Actions), no tu celular. Deja todo en la carpeta datos/.
set -uo pipefail

BBOX="-69.02,-33.74,-67.94,-32.70"        # oeste,sur,este,norte
OBBOX="-33.74,-69.02,-32.70,-67.94"       # sur,oeste,norte,este (formato Overpass)
MES=$(date -u +%Y-%m)
OUT="${GITHUB_OUTPUT:-/dev/null}"

if [ -f datos/info.json ] && [ -f datos/caminos.json ] && [ "${FORZAR:-false}" != "true" ] && grep -q "\"mes\": \"$MES\"" datos/info.json; then
  echo "Los datos de este mes ya están listos."
  echo "nuevo=false" >> "$OUT"
  exit 0
fi

rm -rf datos tmp
mkdir -p datos tmp

# 1) Herramienta para recortar mapas (pmtiles)
gh release download --repo protomaps/go-pmtiles --pattern '*Linux_x86_64.tar.gz' --dir tmp \
  && tar -xzf tmp/*Linux_x86_64.tar.gz -C tmp
PM=tmp/pmtiles
if [ ! -x "$PM" ]; then echo "No se pudo bajar pmtiles"; exit 1; fi

# 2) Mapa base (calles, nombres, ríos) de OpenStreetMap, armado por Protomaps
KEY=$(curl -fsSL --retry 3 https://build-metadata.protomaps.dev/builds.json \
  | jq -r '[.[] | select((.version // "") | startswith("4."))] | sort_by(.key) | last | .key // empty')
if [ -n "$KEY" ]; then
  echo "Mapa base: $KEY"
  "$PM" extract "https://build.protomaps.com/$KEY" datos/base.pmtiles --bbox="$BBOX" --maxzoom=14 \
    || { echo "Falló el mapa base"; rm -f datos/base.pmtiles; }
else
  echo "No encontré el mapa base del día"
fi

# 3) Casas: edificios de Overture Maps (OpenStreetMap, Microsoft y Google)
REL=$(curl -fsSL --retry 3 https://stac.overturemaps.org/catalog.json | jq -r '.latest // empty' || true)
for R in "$REL" 2026-11-18.0 2026-10-22.0 2026-09-23.0; do
  [ -z "$R" ] && continue
  echo "Casas: probando $R"
  if "$PM" extract "https://overturemaps-extras-us-west-2.s3.us-west-2.amazonaws.com/tiles/$R/buildings.pmtiles" \
       datos/casas.pmtiles --bbox="$BBOX" --maxzoom=14; then
    CASAS="$R"; break
  fi
  rm -f datos/casas.pmtiles
done

# 3b) Caminos y huellas detectados en imágenes satelitales (Microsoft, Bing Maps) que no están en el mapa
pip install --quiet pmtiles mapbox-vector-tile shapely 2>/dev/null || pip install --quiet --break-system-packages pmtiles mapbox-vector-tile shapely
if [ -s datos/base.pmtiles ]; then
  if curl -fsSL --retry 3 -o tmp/sa.zip https://usaminedroads.z19.web.core.windows.net/drops/2025.04.28/South_America.zip; then
    unzip -p tmp/sa.zip | python3 herramientas/caminos.py datos/base.pmtiles datos/caminos.json || rm -f datos/caminos.json
  else
    echo "No pude bajar los caminos del satélite"
  fi
  rm -f tmp/sa.zip
fi

# 4) Distritos y calles con nombre (OpenStreetMap, vía Overpass)
pedir() {  # $1 consulta, $2 archivo
  for U in https://overpass-api.de/api/interpreter https://overpass.kumi.systems/api/interpreter https://maps.mail.ru/osm/tools/overpass/api/interpreter; do
    for i in 1 2; do
      if curl -fsS --max-time 300 --data-urlencode "data=$1" "$U" -o "$2" && jq -e '.elements' "$2" >/dev/null 2>&1; then return 0; fi
      sleep 20
    done
  done
  return 1
}
pedir "[out:json][timeout:240];relation[\"boundary\"=\"administrative\"][\"name\"~\"^Distrito \"]($OBBOX);out geom;" tmp/distritos.json \
  || echo '{"elements":[]}' > tmp/distritos.json
pedir "[out:json][timeout:240];way[\"highway\"~\"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|road|track|service)$\"][\"name\"]($OBBOX);out geom;" tmp/calles.json \
  || echo '{"elements":[]}' > tmp/calles.json
python3 herramientas/zonas.py tmp/distritos.json tmp/calles.json herramientas/departamentos.json datos/zonas.json \
  || rm -f datos/zonas.json

if [ ! -s datos/base.pmtiles ] && [ ! -s datos/casas.pmtiles ]; then
  echo "No se pudo bajar nada del mapa. Se publica la app igual y se reintenta en la próxima corrida."
  rm -rf datos tmp
  echo "nuevo=false" >> "$OUT"
  exit 0
fi

# 5) Resumen que lee la app para saber si hay algo nuevo
python3 - "$MES" "${KEY:-}" "${CASAS:-}" <<'PY'
import json, os, sys, datetime
mes, base, casas = sys.argv[1:4]
arch = {f: os.path.getsize('datos/' + f) for f in ('base.pmtiles', 'casas.pmtiles', 'zonas.json', 'caminos.json') if os.path.exists('datos/' + f)}
info = {"id": datetime.datetime.utcnow().strftime('%Y%m%d%H%M'), "mes": mes,
        "fecha": datetime.datetime.utcnow().strftime('%Y-%m-%d'), "base": base, "casas": casas, "archivos": arch}
json.dump(info, open('datos/info.json', 'w'), indent=1)
print(json.dumps(info, indent=1))
PY
rm -rf tmp
echo "nuevo=true" >> "$OUT"
