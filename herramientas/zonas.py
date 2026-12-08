#!/usr/bin/env python3
"""Arma datos/zonas.json: distritos (con su contorno) y calles/carriles con nombre
de San Martín, Junín y Rivadavia, a partir de dos respuestas de Overpass (OpenStreetMap).

Uso: python3 zonas.py DISTRITOS.json CALLES.json departamentos.json SALIDA.json
"""
import json, math, re, sys, unicodedata

def deacc(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')

def nkey(s):
    s = deacc(s).upper()
    s = re.sub(r'[^A-Z0-9 ]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()

def pip(lat, lng, ring):
    ins = False
    j = len(ring) - 1
    for i in range(len(ring)):
        a, b = ring[i], ring[j]
        if (a[0] > lat) != (b[0] > lat) and lng < (b[1] - a[1]) * (lat - a[0]) / (b[0] - a[0]) + a[1]:
            ins = not ins
        j = i
    return ins

def dist_m(a, b):
    r = math.pi / 180
    x = (b[1] - a[1]) * r * math.cos((a[0] + b[0]) / 2 * r)
    y = (b[0] - a[0]) * r
    return 6371000 * math.hypot(x, y)

def simplify(pts, tol):
    """Douglas-Peucker sobre [lat, lng] (tolerancia en grados)."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a][1], pts[a][0]
        bx, by = pts[b][1], pts[b][0]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        best, bi = -1, -1
        for i in range(a + 1, b):
            px, py = pts[i][1], pts[i][0]
            if L == 0:
                d = math.hypot(px - ax, py - ay)
            else:
                t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
                d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
            if d > best:
                best, bi = d, i
        if best > tol:
            keep[bi] = True
            stack += [(a, bi), (bi, b)]
    return [p for p, k in zip(pts, keep) if k]

def rnd(pts):
    return [[round(p[0], 5), round(p[1], 5)] for p in pts]

def assemble(segs):
    """Une tramos de borde (listas de [lat, lng]) en anillos cerrados."""
    key = lambda p: (round(p[0], 7), round(p[1], 7))
    segs = [s[:] for s in segs if len(s) > 1]
    rings = []
    while segs:
        ring = segs.pop(0)
        changed = True
        while key(ring[0]) != key(ring[-1]) and changed:
            changed = False
            for i, s in enumerate(segs):
                if key(s[0]) == key(ring[-1]):
                    ring += s[1:]
                elif key(s[-1]) == key(ring[-1]):
                    ring += s[::-1][1:]
                elif key(s[-1]) == key(ring[0]):
                    ring = s[:-1] + ring
                elif key(s[0]) == key(ring[0]):
                    ring = s[::-1][:-1] + ring
                else:
                    continue
                segs.pop(i)
                changed = True
                break
        if key(ring[0]) != key(ring[-1]):
            ring.append(ring[0])
        if len(ring) >= 4:
            rings.append(ring)
    return rings

def area(r):
    return abs(sum(r[i][1] * r[i + 1][0] - r[i + 1][1] * r[i][0] for i in range(len(r) - 1))) / 2

def main():
    fd, fc, fdep, fout = sys.argv[1:5]
    deps = json.load(open(fdep, encoding='utf-8'))
    def dep_of(lat, lng):
        for k, ring in deps.items():
            if pip(lat, lng, ring):
                return k
        return ''

    # ---- Distritos ----
    distritos = []
    try:
        D = json.load(open(fd, encoding='utf-8'))
    except Exception as e:
        print('Sin distritos:', e)
        D = {'elements': []}
    for el in D.get('elements', []):
        if el.get('type') != 'relation':
            continue
        name = (el.get('tags') or {}).get('name', '')
        name = re.sub(r'^Distrito( de)?\s+', '', name, flags=re.I).strip()
        if not name:
            continue
        segs = []
        for m in el.get('members', []):
            if m.get('type') == 'way' and m.get('role', 'outer') in ('outer', '') and m.get('geometry'):
                segs.append([[g['lat'], g['lon']] for g in m['geometry'] if g])
        rings = assemble(segs)
        if not rings:
            continue
        big = max(rings, key=area)
        c = [sum(p[0] for p in big) / len(big), sum(p[1] for p in big) / len(big)]
        if not pip(c[0], c[1], big):
            c = big[len(big) // 2]
        dep = dep_of(c[0], c[1])
        if not dep:
            continue
        distritos.append({'n': name, 'dep': dep, 'c': [round(c[0], 5), round(c[1], 5)],
                          'r': [rnd(simplify(r, 0.00008)) for r in rings if area(r) > area(big) * 0.002]})
    # un mismo distrito puede venir repetido: quedarse con el de más superficie
    best = {}
    for d in distritos:
        k = (d['dep'], nkey(d['n']))
        if k not in best or area(max(d['r'], key=area)) > area(max(best[k]['r'], key=area)):
            best[k] = d
    distritos = sorted(best.values(), key=lambda d: (d['dep'], nkey(d['n'])))
    dbox = []
    for d in distritos:
        lats = [p[0] for r in d['r'] for p in r]; lngs = [p[1] for r in d['r'] for p in r]
        dbox.append((min(lats), max(lats), min(lngs), max(lngs), d))
    def dist_of(lat, lng):
        for a, b, c, e, d in dbox:
            if a <= lat <= b and c <= lng <= e and any(pip(lat, lng, r) for r in d['r']):
                return d['n']
        return ''

    # ---- Calles y carriles ----
    try:
        R = json.load(open(fc, encoding='utf-8'))
    except Exception as e:
        print('Sin calles:', e)
        R = {'elements': []}
    RANK = {'motorway': 6, 'trunk': 6, 'primary': 5, 'secondary': 4, 'tertiary': 3, 'unclassified': 2,
            'residential': 1, 'living_street': 1, 'road': 1, 'track': 1, 'service': 0}
    grupos = {}
    for el in R.get('elements', []):
        if el.get('type') != 'way' or not el.get('geometry'):
            continue
        t = el.get('tags') or {}
        name = (t.get('name') or '').strip()
        if not name:
            continue
        line = [[g['lat'], g['lon']] for g in el['geometry'] if g]
        if len(line) < 2:
            continue
        mid = line[len(line) // 2]
        dep = dep_of(mid[0], mid[1])
        if not dep:
            continue
        grupos.setdefault((dep, nkey(name)), []).append({'name': name, 'line': line, 'rank': RANK.get(t.get('highway'), 0)})
    calles = []
    for (dep, k), ways in grupos.items():
        n = len(ways)
        parent = list(range(n))
        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        ends = [(w['line'][0], w['line'][-1]) for w in ways]
        for i in range(n):
            for j in range(i + 1, n):
                if find(i) == find(j):
                    continue
                if any(dist_m(a, b) <= 60 for a in ends[i] for b in ends[j]):
                    parent[find(i)] = find(j)
        comps = {}
        for i in range(n):
            comps.setdefault(find(i), []).append(ways[i])
        for ws in comps.values():
            names = {}
            for w in ws:
                names[w['name']] = names.get(w['name'], 0) + 1
            disp = max(names, key=names.get)
            lines = [rnd(simplify(w['line'], 0.00005)) for w in ws]
            km = sum(dist_m(l[i], l[i + 1]) for w in ws for l in [w['line']] for i in range(len(l) - 1)) / 1000
            ds = {}
            for w in ws:
                for p in w['line'][::max(1, len(w['line']) // 4)]:
                    d = dist_of(p[0], p[1])
                    if d:
                        ds[d] = ds.get(d, 0) + 1
            rank = max(w['rank'] for w in ws)
            imp = bool(re.match(r'^(carril|ruta|avenida|av\.?|callej[oó]n|costa canal)\b', disp, re.I)) or rank >= 3 or km >= 3
            calles.append({'n': disp, 'dep': dep, 'ds': sorted(ds, key=ds.get, reverse=True)[:6],
                           'km': round(km, 2), 'i': 1 if imp else 0, 'l': lines})
    calles.sort(key=lambda c: (c['dep'], -c['i'], -c['km'], nkey(c['n'])))
    out = {'v': 1, 'distritos': distritos, 'calles': calles}
    json.dump(out, open(fout, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print('zonas.json:', len(distritos), 'distritos,', len(calles), 'calles')

if __name__ == '__main__':
    main()
