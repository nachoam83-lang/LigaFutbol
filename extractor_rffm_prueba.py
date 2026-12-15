"""Prueba de acceso a la web de la RFFM (Fútbol 7, Comunidad de Madrid). SOLO LECTURA, pocas peticiones y con pausas.
Guarda una muestra en datos_rffm_muestra.json para ver estados HTTP y la forma de los datos. No toca nada más."""
import json
import re
import sys
import time

import requests

BASE = "https://www.rffm.es"
UA = {"User-Agent": "Mozilla/5.0 (compatible; LigaFutbol-prueba; uso personal, pocas peticiones)", "Accept-Language": "es-ES,es;q=0.9"}
TEMPORADA, TIPOJUEGO = "22", "2"  # 22 = 2026-2027; tipojuego 2 = Fútbol-7 (a confirmar con /api/game-types)
out = {"peticiones": []}


def pedir(ruta, **params):
    time.sleep(1.5)
    r = {"ruta": ruta, "params": params}
    try:
        resp = requests.get(BASE + ruta, params=params, headers=UA, timeout=30)
        r.update(estado=resp.status_code, tipo=resp.headers.get("content-type"), bytes=len(resp.content), servidor=resp.headers.get("server"))
        out["peticiones"].append(r)
        return resp
    except Exception as e:
        r["error"] = str(e)[:200]
        out["peticiones"].append(r)
        return None


def recorte(obj, n=6):
    if isinstance(obj, list):
        return [recorte(x, n) for x in obj[:n]]
    if isinstance(obj, dict):
        return {k: recorte(v, n) for k, v in list(obj.items())[:40]}
    return obj


def next_data(resp):
    if resp is None or resp.status_code != 200:
        return None
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', resp.text, re.S)
    return json.loads(m.group(1)) if m else None


r = pedir("/robots.txt")
out["robots"] = r.text[:3000] if r is not None and r.status_code == 200 else None
for ruta in ("/api/seasons", "/api/game-types"):
    r = pedir(ruta)
    try:
        out[ruta] = recorte(r.json(), 20) if r is not None and r.status_code == 200 else None
    except Exception as e:
        out[ruta] = f"no JSON: {e}"
r = pedir("/api/competitions", temporada=TEMPORADA, tipojuego=TIPOJUEGO)
comps = []
try:
    comps = r.json() if r is not None and r.status_code == 200 else []
    out["competiciones_n"] = len(comps) if isinstance(comps, list) else None
    out["competiciones_muestra"] = [{k: c.get(k) for k in ("codigo", "nombre", "NombreCategoria", "ptos_ganado", "ptos_empatado", "minutos_juego", "numero_partes")} for c in comps] if isinstance(comps, list) else None
except Exception as e:
    out["competiciones_muestra"] = f"no JSON: {e}"

elegida = None
if isinstance(comps, list):
    for c in comps:
        txt = json.dumps(c, ensure_ascii=False).upper()
        if "BENJAM" in txt or "ALEV" in txt:
            elegida = c
            break
    elegida = elegida or (comps[0] if comps else None)
out["competicion_elegida"] = elegida
cid = None
if isinstance(elegida, dict):
    for k in ("Codigo", "codigo", "cod_competicion", "Id", "id", "CodCompeticion", "competicion"):
        if elegida.get(k):
            cid = elegida[k]
            break
grupo = None
if cid:
    r = pedir("/api/groups", competicion=cid)
    try:
        grupos = r.json() if r is not None and r.status_code == 200 else []
        out["grupos_muestra"] = recorte(grupos, 10)
        g = grupos[0] if isinstance(grupos, list) and grupos else None
        if isinstance(g, dict):
            for k in ("Codigo", "codigo", "cod_grupo", "Id", "id", "CodGrupo", "grupo"):
                if g.get(k):
                    grupo = g[k]
                    break
    except Exception as e:
        out["grupos_muestra"] = f"no JSON: {e}"
if cid and grupo:
    for nombre, ruta in (("calendario", "/competicion/calendario"), ("clasificaciones", "/competicion/clasificaciones")):
        r = pedir(ruta, temporada=TEMPORADA, tipojuego=TIPOJUEGO, competicion=cid, grupo=grupo, jornada="1")
        nd = next_data(r)
        pp = (nd or {}).get("props", {}).get("pageProps") if nd else None
        GRANDES = {"global", "categories", "notices", "sidebar", "seasons", "gameTypes"}
        out[nombre] = {"hay_next_data": nd is not None, "claves_pageProps": list(pp.keys()) if isinstance(pp, dict) else None,
                       "muestra": recorte({k: v for k, v in pp.items() if k not in GRANDES}, 3) if pp else None}
    for ruta, prm in (("/api/standings", {"idGroup": grupo, "round": ""}), ("/api/group-rounds", {"idGroup": grupo, "fetchBy": "standings"}),
                      ("/api/results", {"idGroup": grupo, "round": "1"}), ("/api/scorers", {"idGroup": grupo, "idCompetition": cid})):
        r = pedir(ruta, **prm)
        try:
            out[ruta] = recorte(r.json(), 3) if r is not None and r.status_code == 200 else None
        except Exception as e:
            out[ruta] = f"no JSON: {e}"
    # lista completa de competiciones y sus grupos (solo nombres), para ver el volumen de Fútbol 7
    resumen = []
    for c in (comps if isinstance(comps, list) else []):
        if c.get("Activa") != "1":
            continue
        rg = pedir("/api/groups", competicion=c.get("codigo"))
        try:
            gs = rg.json() if rg is not None and rg.status_code == 200 else []
        except Exception:
            gs = []
        resumen.append({"competicion": c.get("codigo"), "nombre": c.get("nombre"), "grupos": [(g.get("codigo"), g.get("nombre"), g.get("total_equipos"), g.get("total_jornadas")) for g in gs]})
    out["resumen_f7"] = resumen
out["peticiones"] = out["peticiones"][:14] + [{"resto_peticiones": len(out["peticiones"]) - 14}]
txt = json.dumps(out, ensure_ascii=False, indent=1)
open("datos_rffm_muestra.json", "w", encoding="utf-8").write(txt[:300000])
print(json.dumps(out["peticiones"], ensure_ascii=False, indent=1))
sys.exit(0)
