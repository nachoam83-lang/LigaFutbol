"""Extractor de la RFFM (Fútbol 7, Comunidad de Madrid). Solo lectura, con pausas, uso personal.

Dos modos:
  python extractor_rffm.py --catalogo   -> datos_rffm_catalogo.json (competiciones, grupos y equipos de cada grupo). Lento (~10 min), 1 vez por semana.
  python extractor_rffm.py --escudos    -> solo descarga los escudos del catálogo ya guardado (~5 min).
  python extractor_rffm.py              -> datos_rffm.json (calendario, resultados y clasificación SOLO de los grupos seguidos).

Los grupos seguidos salen de datos_rffm_seguidos.json (lo rellena la app al guardar un equipo) y de las suscripciones push (Worker).
Usa solo páginas permitidas por robots.txt (calendario y clasificaciones). No toca fichaequipo, fichajugador ni acta-partido.
Los datos se guardan en el mismo formato que ECM (deporte "5") para reutilizar la app.
"""
import hashlib
import io
import json
import os
import re
import sys
import time
import traceback
import urllib.request
from datetime import date, datetime

import requests

BASE = "https://www.rffm.es"
UA = {"User-Agent": "Mozilla/5.0 (compatible; LigaFutbol; uso personal, pocas peticiones)", "Accept-Language": "es-ES,es;q=0.9"}
TIPOJUEGO = "2"          # Fútbol-7
ID_DEPORTE = "5"         # id interno de la app para "Fútbol 7 (RFFM)"
PAUSA = 1.5
ARCH_CATALOGO, ARCH_DATOS, ARCH_SEGUIDOS = "datos_rffm_catalogo.json", "datos_rffm.json", "datos_rffm_seguidos.json"
DIR_ESC = os.path.join("static", "escudos", "rffm")   # carpeta ya ignorada por Render (static/escudos/**)
SESION = requests.Session()
SESION.headers.update(UA)


def pedir(ruta, **params):
    """GET con pausa y 2 reintentos. Devuelve la respuesta o lanza la última excepción."""
    ultimo = None
    for intento in range(3):
        time.sleep(PAUSA * (intento + 1))
        try:
            r = SESION.get(BASE + ruta, params=params, timeout=30)
            if r.status_code == 200:
                return r
            ultimo = RuntimeError(f"HTTP {r.status_code} en {ruta}")
        except Exception as e:
            ultimo = e
    raise ultimo


def next_data(resp):
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', resp.text, re.S)
    if not m:
        raise RuntimeError("la página no trae __NEXT_DATA__ (¿cambió la web?)")
    return json.loads(m.group(1)).get("props", {}).get("pageProps", {})


def temporada_actual():
    try:
        hoy = date.today().isoformat()
        for t in pedir("/api/seasons").json():
            if t["fecha_inicio"] <= hoy <= t["fecha_fin"]:
                return str(t["cod_temporada"])
    except Exception as e:
        print(f"⚠️ No se pudo leer la temporada: {e}")
    return os.getenv("RFFM_TEMPORADA", "22")


def num(x, defecto=0):
    try:
        return int(str(x).strip())
    except Exception:
        return defecto


def escudo(ruta):
    if not ruta:
        return ""
    ruta = ruta.split("?")[0]
    return ruta if ruta.startswith("http") else BASE + ruta


def nombre_escudo(url):
    """Nombre del archivo local de un escudo. La app calcula el mismo nombre (main.py) a partir de la URL original."""
    return hashlib.sha1(url.split("?")[0].encode("utf-8")).hexdigest()[:16] + ".png"


def bajar_escudos(urls, maximo=80):
    """Descarga los escudos que faltan (reducidos a 96 px, PNG) a static/escudos/rffm. Desde la web de la RFFM no se pueden enlazar directamente."""
    try:
        from PIL import Image
    except ImportError:
        print("⚠️ Falta Pillow: no se guardan escudos.")
        return
    os.makedirs(DIR_ESC, exist_ok=True)
    nuevos = fallos = 0
    for u in sorted({u for u in urls if u and u.startswith(BASE + "/pnfg/pimg/")}):
        ruta = os.path.join(DIR_ESC, nombre_escudo(u))
        if os.path.exists(ruta):
            continue
        if nuevos + fallos >= maximo:
            print(f"ℹ️ Límite de {maximo} escudos por pasada; el resto en la siguiente.")
            break
        try:
            time.sleep(0.5)
            r = SESION.get(u, timeout=30)
            if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
                raise RuntimeError(f"HTTP {r.status_code} {r.headers.get('content-type')}")
            im = Image.open(io.BytesIO(r.content)).convert("RGBA")
            im.thumbnail((96, 96))
            im.save(ruta, "PNG", optimize=True)
            nuevos += 1
        except Exception as e:
            fallos += 1
            print(f"⚠️ Escudo {u.split('/')[-1]}: {e}")
    print(f"🛡️ Escudos nuevos: {nuevos} · fallidos: {fallos}")


def fecha_iso(fecha, hora):
    """'07-10-2026' + '19:00' -> '2026-10-07T19:00:00' (sin hora -> 00:00, la app lo toma como 'sin hora')."""
    try:
        d, m, a = str(fecha).split("-")
        h, mi = (str(hora).strip() or "00:00").split(":")[:2]
        return f"{int(a):04d}-{int(m):02d}-{int(d):02d}T{int(h):02d}:{int(mi):02d}:00"
    except Exception:
        return ""


# ───────────────────────── Catálogo ─────────────────────────
def catalogo():
    temporada = temporada_actual()
    comps = pedir("/api/competitions", temporada=temporada, tipojuego=TIPOJUEGO).json()
    salida, equipos = [], {}
    previo = {}
    try:
        with open(ARCH_CATALOGO, encoding="utf-8") as f:
            previo = json.load(f).get("equipos", {})
    except Exception:
        pass
    for c in comps:
        if str(c.get("Activa")) != "1":
            continue
        try:
            grupos = pedir("/api/groups", competicion=c["codigo"]).json()
        except Exception as e:
            print(f"⚠️ Sin grupos para {c.get('nombre')}: {e}")
            continue
        if not grupos:
            continue
        salida.append({"Id": num(c["codigo"]), "IdCategoria": 0, "Nombre": c["nombre"].strip(),
                       "Grupos": [{"Id": num(g["codigo"]), "Nombre": g["nombre"].strip().title(), "Equipos": num(g.get("total_equipos")),
                                   "Jornadas": num(g.get("total_jornadas"))} for g in grupos]})
        for g in grupos:
            gid = str(num(g["codigo"]))
            try:
                pp = next_data(pedir("/competicion/clasificaciones", temporada=temporada, tipojuego=TIPOJUEGO,
                                     competicion=c["codigo"], grupo=g["codigo"], jornada="1"))
                filas = (pp.get("standings") or {}).get("clasificacion") or []
                equipos[gid] = [{"n": f["nombre"].strip(), "e": escudo(f.get("url_img"))} for f in filas if f.get("nombre")]
                print(f"  {c['nombre']} · {g['nombre']}: {len(equipos[gid])} equipos")
            except Exception as e:
                equipos[gid] = previo.get(gid, [])
                print(f"⚠️ {c['nombre']} · {g['nombre']}: {e}")
    res = {"temporada": temporada, "generado": datetime.now().isoformat(timespec="seconds"), "competiciones": salida, "equipos": equipos}
    bajar_escudos([e["e"] for v in equipos.values() for e in v], maximo=600)
    if len(salida) < 5 or len(equipos) < 50:
        print("❌ Catálogo sospechosamente pequeño; no se guarda.")
        return 1
    with open(ARCH_CATALOGO, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    print(f"✅ Catálogo: {len(salida)} competiciones, {len(equipos)} grupos")
    return 0


# ───────────────────────── Datos de grupos seguidos ─────────────────────────
def seguidos():
    """{(competicion, grupo)} desde el archivo del repo y desde los equipos con push (d == '5')."""
    res = set()
    try:
        with open(ARCH_SEGUIDOS, encoding="utf-8") as f:
            for x in json.load(f):
                res.add((str(x["c"]), str(x["g"])))
    except Exception:
        pass
    base, clave = os.getenv("ECM_WORKER"), os.getenv("ECM_WORKER_KEY")
    if base and clave:
        try:
            req = urllib.request.Request(base.rstrip("/") + "/push/subs", headers={"X-Key": clave, "User-Agent": "ligafutbol-rffm"})
            with urllib.request.urlopen(req, timeout=30) as r:
                for s in json.loads(r.read().decode()):
                    for e in s.get("equipos", []):
                        if str(e.get("d")) == ID_DEPORTE and e.get("c") and e.get("g"):
                            res.add((str(e["c"]), str(e["g"])))
        except Exception as e:
            print(f"ℹ️ No se leyeron las suscripciones push: {e}")
    return sorted(res)


def partido(raw, grupo, comp_nombre, grupo_nombre, jornada_id, num_jornada, fecha_jornada, ahora):
    gl, gv = str(raw.get("goles_casa", "")).strip(), str(raw.get("goles_visitante", "")).strip()
    fh = fecha_iso(raw.get("fecha"), raw.get("hora"))
    jugado = gl != "" and gv != "" and bool(fh) and datetime.fromisoformat(fh) <= ahora
    campo = (raw.get("campo") or "").strip()
    return {
        "Id": num(raw.get("codacta")), "IdCategoria": 0, "IdJornada": num(jornada_id), "IdGrupo": num(grupo),
        "EstadoPartido": "Disputado sin Incidencias" if jugado else "Pendiente de Jugar",
        "Campo": campo, "CampoJuego": {"Nombre": campo, "Direccion": campo, "CP": "", "Municipio": ""},
        "IdEquipoLocal": num(raw.get("codigo_equipo_local")), "EquipoLocal": (raw.get("equipo_local") or "").strip(),
        "URLEscudoEquipoLocal": escudo(raw.get("escudo_equipo_local")),
        "IdEquipoVisitante": num(raw.get("codigo_equipo_visitante")), "EquipoVisitante": (raw.get("equipo_visitante") or "").strip(),
        "URLEscudoEquipoVisitante": escudo(raw.get("escudo_equipo_visitante")),
        "FechaHora": fh or fecha_jornada,
        "ResultadoEquipoLocal": num(gl) if jugado else 0, "ResultadoEquipoVisitante": num(gv) if jugado else 0,
        "FechaJornada": fecha_jornada, "Competicion": comp_nombre, "Grupo": grupo_nombre,
        "NumeroJornada": num_jornada, "Cerrado": bool(jugado),
    }


def fecha_de_jornada(texto):
    """'1 (10-10-2026)' -> '2026-10-10T00:00:00'"""
    m = re.search(r"\((\d{2})-(\d{2})-(\d{4})\)", texto or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}T00:00:00" if m else ""


def extraer_grupo(temporada, comp, grupo, ahora):
    clave = f"{ID_DEPORTE}_{comp}_0_{grupo}"
    pp = next_data(pedir("/competicion/calendario", temporada=temporada, tipojuego=TIPOJUEGO, competicion=comp, grupo=grupo, jornada="1"))
    cal = pp.get("calendar") or {}
    rondas = cal.get("rounds") or []
    if not rondas:
        raise RuntimeError(f"calendario vacío (claves: {list(pp.keys())}, calendar: {str(cal)[:200]})")
    comp_nombre, grupo_nombre = (cal.get("competicion") or "").strip(), (cal.get("grupo") or "").strip().title()
    jornadas, partidos = [], []
    for r in rondas:
        if not isinstance(r, dict):
            continue
        n = num(r.get("codjornada"))
        fj = fecha_de_jornada(r.get("jornada"))
        jornadas.append({"Id": n, "NumeroJornada": n, "Fecha": fj})
        for raw in r.get("equipos") or []:
            if isinstance(raw, dict) and raw.get("equipo_local") and raw.get("equipo_visitante"):
                partidos.append(partido(raw, grupo, comp_nombre, grupo_nombre, n, n, fj, ahora))
    jornadas.sort(key=lambda j: j["NumeroJornada"])
    # Clasificación oficial en la última jornada con partidos jugados
    ultima = max([p["NumeroJornada"] for p in partidos if p["Cerrado"]] or [1])
    pc = next_data(pedir("/competicion/clasificaciones", temporada=temporada, tipojuego=TIPOJUEGO, competicion=comp, grupo=grupo, jornada=str(ultima)))
    clasif = []
    for f in ((pc.get("standings") or {}).get("clasificacion") or []):
        if not isinstance(f, dict) or not f.get("nombre"):
            continue
        clasif.append({"NombreEquipo": f["nombre"].strip(), "URLEscudo": escudo(f.get("url_img")),
                       "Puntos": num(f.get("puntos")), "Jugados": num(f.get("jugados")), "PJ": num(f.get("jugados")),
                       "PG": num(f.get("ganados")), "PE": num(f.get("empatados")), "PP": num(f.get("perdidos")),
                       "GF": num(f.get("goles_a_favor")), "GC": num(f.get("goles_en_contra")), "Posicion": num(f.get("posicion"))})
    # Jornada "actual": la primera con algún partido sin jugar (o la última)
    num_actual = next((j["NumeroJornada"] for j in jornadas if any(not p["Cerrado"] for p in partidos if p["NumeroJornada"] == j["NumeroJornada"])), jornadas[-1]["NumeroJornada"])
    idx = next(i for i, j in enumerate(jornadas) if j["NumeroJornada"] == num_actual)
    con = lambda j: {**j, "Enfrentamientos": [p for p in partidos if p["NumeroJornada"] == j["NumeroJornada"]]}
    calendario = {"previous": con(jornadas[idx - 1]) if idx > 0 else None, "jornada": con(jornadas[idx]),
                  "next": con(jornadas[idx + 1]) if idx + 1 < len(jornadas) else None, "jornadas": jornadas}
    return clave, calendario, partidos, clasif


def datos():
    temporada = temporada_actual()
    ahora = datetime.now()
    previo = {}
    try:
        with open(ARCH_DATOS, encoding="utf-8") as f:
            previo = json.load(f)
    except Exception:
        pass
    seg = seguidos()
    print(f"📋 Grupos seguidos: {len(seg)}")
    out = {"temporada": temporada, "generado": datetime.now().isoformat(timespec="seconds"),
           "calendario": {}, "resultados": {}, "clasificacion": {}}
    fallos = 0
    for comp, grupo in seg:
        try:
            clave, cal, partidos, clasif = extraer_grupo(temporada, comp, grupo, ahora)
            out["calendario"][clave], out["resultados"][clave], out["clasificacion"][clave] = cal, partidos, clasif
            print(f"  ✔ {clave}: {len(partidos)} partidos, {len(cal['jornadas'])} jornadas, {len(clasif)} equipos")
        except Exception as e:
            fallos += 1
            clave = f"{ID_DEPORTE}_{comp}_0_{grupo}"
            print(f"  ⚠️ {clave}: {e}")
            print("".join(traceback.format_exc().splitlines(keepends=True)[-6:]))
            for k in ("calendario", "resultados", "clasificacion"):       # se conserva lo último bueno
                if clave in previo.get(k, {}):
                    out[k][clave] = previo[k][clave]
    if seg and fallos == len(seg) and not out["resultados"]:
        print("❌ Todas las peticiones fallaron; no se sobrescribe el archivo.")
        return 1
    urls = [p.get(k) for l in out["resultados"].values() for p in l for k in ("URLEscudoEquipoLocal", "URLEscudoEquipoVisitante")]
    urls += [f.get("URLEscudo") for l in out["clasificacion"].values() for f in l]
    bajar_escudos(urls)
    nuevo = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
    ant = {k: v for k, v in previo.items() if k != "generado"}
    if json.dumps({k: v for k, v in out.items() if k != "generado"}, ensure_ascii=False, separators=(",", ":")) == json.dumps(ant, ensure_ascii=False, separators=(",", ":")):
        print("ℹ️ Sin cambios.")
        return 0
    with open(ARCH_DATOS, "w", encoding="utf-8") as f:
        f.write(nuevo)
    print(f"✅ {ARCH_DATOS}: {len(out['resultados'])} grupos")
    return 0


def solo_escudos():
    """Descarga los escudos del catálogo ya guardado (sin volver a leer los 301 grupos)."""
    with open(ARCH_CATALOGO, encoding="utf-8") as f:
        cat = json.load(f)
    bajar_escudos([e["e"] for v in cat["equipos"].values() for e in v], maximo=600)
    return 0


if __name__ == "__main__":
    sys.exit(catalogo() if "--catalogo" in sys.argv else solo_escudos() if "--escudos" in sys.argv else datos())
