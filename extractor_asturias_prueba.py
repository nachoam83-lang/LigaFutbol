"""Prueba de acceso a futbolasturiano.es (robots.txt: permitido a todos). SOLO LECTURA, pocas peticiones y con pausas.
Guarda estados HTTP y el HTML (sin scripts ni estilos) en datos_asturias_muestra.json. No toca nada más."""
import json
import re
import time

import requests

BASE = "https://www.futbolasturiano.es"
UA = {"User-Agent": "Mozilla/5.0 (compatible; LigaFutbol-prueba; uso personal, pocas peticiones)", "Accept-Language": "es-ES,es;q=0.9"}
RUTAS = ["/robots.txt", "/sitemap_index.xml", "/categoria/1asturfutbol/", "/categoria/2asturfutbol/", "/categoria/3asturfutbol/"]
out = {"peticiones": []}
paginas = {}
for ruta in RUTAS:
    time.sleep(2)
    r = {"ruta": ruta}
    try:
        resp = requests.get(BASE + ruta, headers=UA, timeout=30)
        txt = resp.text
        r.update(estado=resp.status_code, tipo=resp.headers.get("content-type"), bytes=len(resp.content))
        limpio = re.sub(r"<(script|style|svg|noscript)\b.*?</\1>", "", txt, flags=re.S | re.I)
        limpio = re.sub(r"<!--.*?-->", "", limpio, flags=re.S)
        limpio = re.sub(r"\s+", " ", limpio)
        r["html"] = limpio[:120000]
        r["enlaces"] = sorted(set(re.findall(r'href="(https://www\.futbolasturiano\.es/(?:equipo|evento|jugador)[^"]*)"', txt)))[:40]
    except Exception as e:
        r["error"] = str(e)[:200]
    out["peticiones"].append(r)
    print(ruta, r.get("estado"), r.get("bytes"), r.get("error", ""))
json.dump(out, open("datos_asturias_muestra.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
