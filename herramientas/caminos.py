#!/usr/bin/env python3
"""Arma datos/caminos.json: caminos que Microsoft detectó en las imágenes satelitales
(Bing / Maxar / Airbus) y que NO están en el mapa normal (OpenStreetMap). Sirve para
encontrar entradas a fincas y huellas hasta casas que el mapa no muestra.

Uso: unzip -p South_America.zip | python3 caminos.py base.pmtiles SALIDA.json
(lee por la entrada estándar las filas "ARG<TAB>geojson" del archivo de Microsoft)
"""
import gzip, json, math, sys
from shapely.geometry import LineString, shape, box
from shapely.strtree import STRtree

W, S, E, N = -69.02, -33.74, -67.94, -32.70
LAT0 = (S + N) / 2
KX, KY = 111320 * math.cos(math.radians(LAT0)), 110540

def xy(lon, lat): return (lon * KX, lat * KY)
def ll(x, y): return (x / KX, y / KY)

def osm_lines(path):
    """Todas las calles, carriles y huellas que ya están en el mapa base (zoom 14)."""
    lines = []
    try:
        from pmtiles.reader import Reader, MmapSource, all_tiles
        import mapbox_vector_tile
    except Exception as e:
        print('Sin herramientas para leer el mapa base:', e); return lines
    try:
        f = open(path, 'rb')
    except Exception as e:
        print('Sin mapa base:', e); return lines
    rd = Reader(MmapSource(f))
    for (z, x, y), data in all_tiles(rd.get_bytes):
        if z != 14: continue
        try: data = gzip.decompress(data)
        except Exception: pass
        try: t = mapbox_vector_tile.decode(data)
        except Exception: continue
        roads = t.get('roads')
        if not roads: continue
        ext = roads.get('extent', 4096); n = 2 ** z
        def conv(px, py):
            lon = (x + px / ext) / n * 360 - 180
            yy = y + (ext - py) / ext  # mapbox_vector_tile da y hacia arriba
            lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * yy / n))))
            return xy(lon, lat)
        for ft in roads['features']:
            g = ft['geometry']; cs = g['coordinates']
            parts = [cs] if g['type'] == 'LineString' else cs if g['type'] == 'MultiLineString' else []
            for p in parts:
                if len(p) > 1: lines.append(LineString([conv(*q) for q in p]))
    f.close()
    print('Calles del mapa base:', len(lines))
    return lines

def main():
    base, out = sys.argv[1], sys.argv[2]
    osm = osm_lines(base)
    tree = STRtree(osm) if osm else None
    bb = box(W, S, E, N)
    res, total, leidas = [], 0.0, 0
    for row in sys.stdin:
        if not row.startswith('ARG'): continue
        try: g = json.loads(row.split('\t', 1)[1])
        except Exception: continue
        geom = g.get('geometry', g)
        try: sh = shape(geom)
        except Exception: continue
        if not sh.intersects(bb): continue
        leidas += 1
        parts = [sh] if sh.geom_type == 'LineString' else list(getattr(sh, 'geoms', []))
        for ln in parts:
            pts = [xy(*c[:2]) for c in ln.coords]
            if len(pts) < 2: continue
            L = LineString(pts)
            if L.length < 25: continue
            # recorre el camino cada 8 m y se queda con los tramos que no coinciden con una calle conocida
            k = max(2, int(L.length / 8) + 1)
            muestras = [L.interpolate(i / (k - 1), normalized=True) for i in range(k)]
            libre = []
            for p in muestras:
                cerca = False
                if tree is not None:
                    for j in tree.query(p.buffer(14)):
                        if osm[j].distance(p) <= 14: cerca = True; break
                libre.append(not cerca)
            tramo = []
            for p, ok in zip(muestras + [None], libre + [False]):
                if ok: tramo.append(p); continue
                if len(tramo) >= 4:
                    t = LineString([(q.x, q.y) for q in tramo]).simplify(3)
                    if t.length >= 30:
                        res.append([[round(c[1], 5), round(c[0], 5)] for c in (ll(*q) for q in t.coords)])
                        total += t.length
                tramo = []
    json.dump({'v': 1, 'l': res}, open(out, 'w'), separators=(',', ':'))
    print(f'Caminos del satélite en la zona: {leidas}; nuevos (no estaban en el mapa): {len(res)} tramos, {total/1000:.0f} km')

if __name__ == '__main__':
    main()
