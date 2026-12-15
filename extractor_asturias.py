"""Fútbol Asturias (deporte "6"): lee futbolasturiano.es (su robots.txt lo permite) y escribe datos_asturias.json con el mismo formato que ECM.
Fase 1: 1ª Asturfútbol (un grupo). Pocas peticiones y con pausa. Uso: python extractor_asturias.py"""
import html as _html
import json
import re
import sys
import time
import traceback
import zlib
from datetime import datetime

import requests

BASE = "https://www.futbolasturiano.es"
UA = {"User-Agent": "Mozilla/5.0 (compatible; LigaFutbol; uso personal, pocas peticiones)", "Accept-Language": "es-ES,es;q=0.9"}
ID_DEPORTE = "6"
ARCH = "datos_asturias.json"
MAX_GOLEADORES = 40
# (id competición, nombre, ruta, id grupo, nombre grupo)
COMPETICIONES = [(70001, "1ª Asturfútbol", "/categoria/1asturfutbol/", 1, "Grupo único")]
MESES = {"Ene": 1, "Feb": 2, "Mar": 3, "Abr": 4, "May": 5, "Jun": 6, "Jul": 7, "Ago": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dic": 12}


def limpio(s):
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def ident(texto):
    return zlib.crc32((texto or "").encode("utf-8")) & 0x7FFFFFFF


def num(x, d=0):
    try:
        return int(str(x).strip())
    except Exception:
        return d


def pedir(ruta):
    time.sleep(2)
    r = requests.get(BASE + ruta, headers=UA, timeout=40)
    r.encoding = "utf-8"
    r.raise_for_status()
    return r.text


def secciones(h):
    h = re.sub(r"<(script|style|svg|noscript)\b.*?</\1>", "", h, flags=re.S | re.I)
    h = re.sub(r"\s+", " ", h)
    marcas = sorted((m.start(), m.group(1)) for m in re.finditer(r'id="(fal-[a-z0-9_-]+)"', h))
    return {k: h[p:(marcas[i + 1][0] if i + 1 < len(marcas) else len(h))] for i, (p, k) in enumerate(marcas)}


def temporada_inicio(sec_inicio):
    m = re.search(r"(\d{4})\s*/\s*(\d{4})", sec_inicio or "")
    return int(m.group(1)) if m else (datetime.now().year if datetime.now().month >= 7 else datetime.now().year - 1)


def clasificacion(sec):
    filas = []
    for tr in re.findall(r'<tr class="(?:odd|even)[^"]*">(.*?)</tr>', sec, flags=re.S):
        c = {k: v for k, v in re.findall(r'<td class="data-(\w+)"[^>]*>(.*?)</td>', tr, flags=re.S)}
        if "name" not in c:
            continue
        filas.append({"NombreEquipo": limpio(c["name"]), "URLEscudo": "", "Posicion": num(limpio(c.get("rank"))),
                      "Puntos": num(limpio(c.get("pts"))), "Jugados": num(limpio(c.get("p"))), "PJ": num(limpio(c.get("p"))),
                      "PG": num(limpio(c.get("w"))), "PE": num(limpio(c.get("d"))), "PP": num(limpio(c.get("l"))),
                      "GF": num(limpio(c.get("f"))), "GC": num(limpio(c.get("a")))})
    return filas


def calendario_partidos(sec, anio0, comp_nombre, grupo_id, grupo_nombre):
    """Partidos de 'Todas las jornadas'. Las fechas vienen sin año: de agosto a diciembre es el año de inicio de temporada; de enero a julio, el siguiente."""
    i = sec.find('data-subpanel="todas"')
    cuerpo = sec[i:] if i >= 0 else sec
    partidos = []
    for bloque in re.split(r'<div class="fa-jornada(?: [^"]*)?">', cuerpo)[1:]:
        sub = limpio(re.search(r'fa-jornada__subtitulo">(.*?)</div>', bloque, flags=re.S).group(1)) if 'fa-jornada__subtitulo' in bloque else ""
        mj = re.search(r"JOR\.\s*(\d+)", sub)
        if not mj:
            continue
        nj = int(mj.group(1))
        for pb in re.findall(r'<div class="fa-jornada__partido">(.*?)</div>(?=<div class="fa-jornada__partido">|<div class="fa-jornada|$)', bloque, flags=re.S):
            f = re.search(r'fa-jornada__fecha">(.*?)</span>', pb, flags=re.S)
            loc = re.search(r'fa-jornada__local" href="[^"]*/equipo/([^/"]+)/">(.*?)</a>', pb, flags=re.S)
            vis = re.search(r'fa-jornada__visitante" href="[^"]*/equipo/([^/"]+)/">(.*?)</a>', pb, flags=re.S)
            mc = re.search(r'fa-jornada__(?:marcador|vs)" href="[^"]*/evento/([^/"]+)/">(.*?)</a>', pb, flags=re.S)
            if not (f and loc and vis):
                continue
            md = re.match(r"(\d{1,2})\s+(\w{3})\s*·?\s*(\d{1,2}):(\d{2})", limpio(f.group(1)))
            if not md or md.group(2) not in MESES:
                continue
            mes = MESES[md.group(2)]
            anio = anio0 if mes >= 8 else anio0 + 1
            fh = f"{anio:04d}-{mes:02d}-{int(md.group(1)):02d}T{int(md.group(3)):02d}:{md.group(4)}:00"
            marc = re.match(r"(\d+)\s*-\s*(\d+)$", limpio(mc.group(2))) if mc else None
            gl, gv = (int(marc.group(1)), int(marc.group(2))) if marc else (0, 0)
            cerrado = bool(marc)
            nl, nv = limpio(loc.group(2)), limpio(vis.group(2))
            partidos.append({
                "Id": ident(mc.group(1) if mc else f"{loc.group(1)}-{vis.group(1)}-{nj}"), "IdCategoria": 0, "IdJornada": nj, "IdGrupo": grupo_id,
                "EstadoPartido": "Disputado sin Incidencias" if cerrado else "Pendiente de Jugar",
                "Campo": "", "CampoJuego": {"Nombre": "", "Direccion": "", "CP": "", "Municipio": ""},
                "IdEquipoLocal": ident(loc.group(1)), "EquipoLocal": nl, "URLEscudoEquipoLocal": "",
                "IdEquipoVisitante": ident(vis.group(1)), "EquipoVisitante": nv, "URLEscudoEquipoVisitante": "",
                "FechaHora": fh, "ResultadoEquipoLocal": gl, "ResultadoEquipoVisitante": gv,
                "FechaJornada": fh[:10] + "T00:00:00", "Competicion": comp_nombre, "Grupo": grupo_nombre,
                "NumeroJornada": nj, "Cerrado": cerrado})
    return partidos


def goleadores(sec):
    i = sec.find('data-subpanel="goleadores"')
    j = sec.find('data-subpanel="porteros"')
    cuerpo = sec[i:(j if j > i else len(sec))] if i >= 0 else sec
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", cuerpo, flags=re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
        if len(tds) >= 3 and num(limpio(tds[2]), -1) >= 0 and limpio(tds[0]):
            out.append({"Jugador": limpio(tds[0]), "Equipo": limpio(tds[1]), "Goles": num(limpio(tds[2]))})
    out.sort(key=lambda g: -g["Goles"])
    for n, g in enumerate(out[:MAX_GOLEADORES], 1):
        g["Posicion"] = n
    return out[:MAX_GOLEADORES]


def armar_calendario(partidos):
    nums = sorted({p["NumeroJornada"] for p in partidos})
    jornadas = [{"Id": n, "NumeroJornada": n, "Fecha": min(p["FechaHora"] for p in partidos if p["NumeroJornada"] == n)[:10] + "T00:00:00"} for n in nums]
    actual = next((n for n in nums if any(not p["Cerrado"] for p in partidos if p["NumeroJornada"] == n)), nums[-1])
    idx = nums.index(actual)
    con = lambda j: {**j, "Enfrentamientos": [p for p in partidos if p["NumeroJornada"] == j["NumeroJornada"]]}
    return {"previous": con(jornadas[idx - 1]) if idx > 0 else None, "jornada": con(jornadas[idx]),
            "next": con(jornadas[idx + 1]) if idx + 1 < len(jornadas) else None, "jornadas": jornadas}


def procesar(h, comp_id, comp_nombre, grupo_id, grupo_nombre):
    s = secciones(h)
    if "fal-inicio" not in s or "fal-calendario" not in s:
        raise RuntimeError("la página no tiene las secciones esperadas (¿cambió la web?)")
    clasif = clasificacion(s["fal-inicio"])
    partidos = calendario_partidos(s["fal-calendario"], temporada_inicio(s["fal-inicio"]), comp_nombre, grupo_id, grupo_nombre)
    if len(clasif) < 4 or len(partidos) < 4:
        raise RuntimeError(f"datos insuficientes (clasificación {len(clasif)}, partidos {len(partidos)})")
    return clasif, partidos, goleadores(s.get("fal-goleadores", ""))


def main():
    previo = {}
    try:
        with open(ARCH, encoding="utf-8") as f:
            previo = json.load(f)
    except Exception:
        pass
    out = {"generado": datetime.now().isoformat(timespec="seconds"), "competiciones": [], "equipos": {},
           "calendario": {}, "resultados": {}, "clasificacion": {}, "goleadores": {}}
    fallos = 0
    for comp_id, comp_nombre, ruta, grupo_id, grupo_nombre in COMPETICIONES:
        clave = f"{ID_DEPORTE}_{comp_id}_0_{grupo_id}"
        try:
            clasif, partidos, gol = procesar(pedir(ruta), comp_id, comp_nombre, grupo_id, grupo_nombre)
            out["calendario"][clave], out["resultados"][clave] = armar_calendario(partidos), partidos
            out["clasificacion"][clave], out["goleadores"][clave] = clasif, gol
            out["equipos"][str(grupo_id)] = [{"n": c["NombreEquipo"], "e": ""} for c in clasif]
            out["competiciones"].append({"Id": comp_id, "IdCategoria": 0, "Nombre": comp_nombre, "Grupos": [{"Id": grupo_id, "Nombre": grupo_nombre}]})
            print(f"✔ {clave}: {len(partidos)} partidos, {len(clasif)} equipos, {len(gol)} goleadores")
        except Exception as e:
            fallos += 1
            print(f"⚠️ {clave}: {e}\n" + "".join(traceback.format_exc().splitlines(keepends=True)[-5:]))
            for k in ("calendario", "resultados", "clasificacion", "goleadores"):
                if clave in previo.get(k, {}):
                    out[k][clave] = previo[k][clave]
            if str(grupo_id) in previo.get("equipos", {}):
                out["equipos"][str(grupo_id)] = previo["equipos"][str(grupo_id)]
            out["competiciones"] = previo.get("competiciones", [])
    if fallos == len(COMPETICIONES) and not out["resultados"]:
        print("❌ Todo falló; no se sobrescribe el archivo.")
        return 1
    clave_cmp = lambda d: json.dumps({k: v for k, v in d.items() if k != "generado"}, ensure_ascii=False, separators=(",", ":"))
    if clave_cmp(out) == clave_cmp(previo):
        print("ℹ️ Sin cambios.")
        return 0
    with open(ARCH, "w", encoding="utf-8") as f:
        f.write(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(f"✅ {ARCH} escrito")
    return 0


if __name__ == "__main__":
    sys.exit(main())
