"""Prueba de acceso a asturfutbol.es (RFFPA). SOLO LECTURA, pocas peticiones y con pausas.
Guarda estados HTTP, robots.txt y fragmentos de HTML en datos_asturias_muestra.json. No toca nada más."""
import json
import re
import time

import requests

BASE = "https://www.asturfutbol.es"
UA = {"User-Agent": "Mozilla/5.0 (compatible; LigaFutbol-prueba; uso personal, pocas peticiones)", "Accept-Language": "es-ES,es;q=0.9"}
RUTAS = [
    "/robots.txt",
    "/pnfg/NPcd/NFG_Mov_LstCompeticiones?cod_primaria=&competicion=1&rt=1",
    "/pnfg/NPcd/NFG_Mov_LstGruposCompeticion?cod_primaria=&buscar=1&codcompeticion=22880347&rt=1",
    "/pnfg/NPcd/NFG_LstCompeticiones_Vis?NPcd_Page=&cod_primaria=1000123&proxima_vez=1",
    "/pnfg/NPcd/NFG_VisClasificacion?cod_primaria=1000120&codgrupo=21752238&codcompeticion=9946996",
    "/pnfg/NPcd/NFG_CmpJornada?cod_primaria=1000120&CodCompeticion=22191385&CodGrupo=22345308&CodTemporada=21&cod_agrupacion=1&CodJornada=1&Sch_Tipo_Juego=1",
]
out = {"peticiones": []}
for ruta in RUTAS:
    time.sleep(2)
    r = {"ruta": ruta}
    try:
        resp = requests.get(BASE + ruta, headers=UA, timeout=30)
        txt = resp.text
        r.update(estado=resp.status_code, tipo=resp.headers.get("content-type"), bytes=len(resp.content), servidor=resp.headers.get("server"),
                 enlaces=sorted(set(re.findall(r'href="([^"]*(?:codcompeticion|CodCompeticion|codgrupo|CodGrupo|cod_primaria)[^"]*)"', txt, flags=re.I)))[:60],
                 inicio=txt[:6000] if ruta == "/robots.txt" else re.sub(r"\s+", " ", txt)[:9000])
    except Exception as e:
        r["error"] = str(e)[:200]
    out["peticiones"].append(r)
    print(ruta, r.get("estado"), r.get("bytes"), r.get("error", ""))
json.dump(out, open("datos_asturias_muestra.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
