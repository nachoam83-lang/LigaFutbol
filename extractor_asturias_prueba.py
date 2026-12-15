"""Prueba de estructura de futbolasturiano.es (robots.txt: permitido). SOLO LECTURA, ~11 peticiones con pausa. Guarda un resumen pequeño."""
import json, re, time
import requests
BASE = "https://www.futbolasturiano.es"
UA = {"User-Agent": "Mozilla/5.0 (compatible; LigaFutbol-prueba; uso personal, pocas peticiones)", "Accept-Language": "es-ES,es;q=0.9"}
CATS = ["1asturfutbol", "2asturfutbol", "3asturfutbol", "3rfef", "2rfef", "primera-rfef", "segunda"]
EQUIPOS = ["ribadesella-cf", "real-oviedo", "cd-covadonga", "real-sporting"]
out = {"cats": {}, "equipos": {}}
def get(ruta):
    time.sleep(2)
    r = requests.get(BASE + ruta, headers=UA, timeout=40); r.encoding = "utf-8"
    return r.status_code, re.sub(r"\s+", " ", re.sub(r"<(script|style|svg|noscript)\b.*?</\1>", "", r.text, flags=re.S | re.I))
for c in CATS:
    st, h = get(f"/categoria/{c}/")
    marcas = [(m.start(), m.group(1)) for m in re.finditer(r'id="(fal-[a-z0-9_-]+)"', h)]
    out["cats"][c] = {"estado": st, "bytes": len(h),
        "marcas": [(p, k, h[max(0, p - 350):p]) for p, k in marcas][:30],
        "captions": re.findall(r'sp-table-caption">([^<]+)', h),
        "tablas": len(re.findall(r"sp-league-table ", h)),
        "subtitulos": sorted(set(re.findall(r'fa-jornada__subtitulo">([^<(]+?)\s*[–-]\s*JOR', h)))[:12],
        "equipos": sorted(set(re.findall(r'/equipo/([^/"]+)/', h)))[:5],
        "tabs_goles": re.findall(r'fa-gol-num', h).__len__()}
for e in EQUIPOS:
    st, h = get(f"/equipo/{e}/")
    imgs = [(m.group(0)[:300], h[max(0, m.start() - 150):m.start()][-150:]) for m in re.finditer(r"<img[^>]+>", h)
            if "cdn.digitalocean" in m.group(0) or "digitaloceanspaces" in m.group(0) or "escudo" in m.group(0).lower()]
    out["equipos"][e] = {"estado": st, "bytes": len(h), "titulo": re.findall(r"<title>(.*?)</title>", h)[:1], "imgs": imgs[:8],
        "og_image": re.findall(r'property="og:image" content="([^"]+)"', h)[:2]}
json.dump(out, open("datos_asturias_muestra.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok")
