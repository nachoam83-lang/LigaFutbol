"""Fútbol Asturias (deporte "6"): lee futbolasturiano.es (su robots.txt lo permite) y escribe datos_asturias.json con el mismo formato que ECM.
Competiciones: Segunda, 1ª/2ª/3ª RFEF y 1ª/2ª/3ª Asturfútbol (varios grupos por página). Escudos: se leen de la página de cada equipo una sola vez
y se guardan reducidos en static/escudos/ast/. Pocas peticiones y con pausa. Uso: python extractor_asturias.py"""
import html as _html
import json
import re
import sys
import time
import hashlib
import io
import os
import traceback
import zlib
from datetime import datetime

import requests

BASE = "https://www.futbolasturiano.es"
UA = {"User-Agent": "Mozilla/5.0 (compatible; LigaFutbol; uso personal, pocas peticiones)", "Accept-Language": "es-ES,es;q=0.9"}
ID_DEPORTE = "6"
ARCH = "datos_asturias.json"
MAX_GOLEADORES = 40
DIR_ESC = "static/escudos/ast"
ARCH_ESC = "datos_asturias_escudos.json"   # slug del equipo -> nombre del archivo de su escudo ("" si no tiene)
ARCH_CAMPOS = "datos_asturias_campos.json" # slug del equipo -> {"e": estadio, "s": superficie} (el campo de sus partidos en casa)
ZONA = {70001: "Asturias, España", 70002: "Asturias, España", 70003: "Asturias, España", 70004: "Asturias, España"}   # para acotar la búsqueda del mapa; el resto, "España"
MAX_ESCUDOS_POR_VUELTA = 60                # límite de páginas de equipo por ejecución (se completa en las siguientes)
# (id competición, nombre, ruta). De mejor a peor nivel. Cada página puede traer varios grupos.
COMPETICIONES = [
    (70007, "Segunda División", "/categoria/segunda/"),
    (70006, "Primera RFEF", "/categoria/primera-rfef/"),
    (70005, "Segunda RFEF", "/categoria/2rfef/"),
    (70004, "Tercera RFEF", "/categoria/3rfef/"),
    (70001, "1ª Asturfútbol", "/categoria/1asturfutbol/"),
    (70002, "2ª Asturfútbol", "/categoria/2asturfutbol/"),
    (70003, "3ª Asturfútbol", "/categoria/3asturfutbol/"),
]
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


def esc_url(slug, escudos):
    f = escudos.get(slug or "", "")
    return f"/ast-escudo/{f}" if f else ""


def grupos_pagina(h):
    """Una página puede traer varios grupos: cada 'fal-inicio' abre uno (con su calendario y goleadores). Devuelve [(nombre del grupo, secciones)]."""
    h = re.sub(r"<(script|style|svg|noscript)\b.*?</\1>", "", h, flags=re.S | re.I)
    h = re.sub(r"\s+", " ", h)
    marcas = sorted((m.start(), m.group(1)) for m in re.finditer(r'id="(fal-[a-z0-9_-]+)"', h))
    grupos = []
    for i, (pos, k) in enumerate(marcas):
        fin = marcas[i + 1][0] if i + 1 < len(marcas) else len(h)
        if k == "fal-inicio":
            grupos.append({"fal-inicio": h[pos:fin]})
        elif grupos:
            grupos[-1][k] = h[pos:fin]
    out = []
    for g in grupos:
        cap = limpio((re.search(r'sp-table-caption">(.*?)</h', g["fal-inicio"], flags=re.S) or [0, ""])[1])
        m = re.search(r"[–-]\s*(Grupo\s*\d+)", cap, flags=re.I)
        out.append((m.group(1).title() if m else "Grupo único", g, cap))
    return out


def temporada_inicio(sec_inicio):
    m = re.search(r"(\d{4})\s*/\s*(\d{4})", sec_inicio or "")
    return int(m.group(1)) if m else (datetime.now().year if datetime.now().month >= 7 else datetime.now().year - 1)


def clasificacion(sec, escudos):
    filas = []
    for tr in re.findall(r'<tr class="(?:odd|even)[^"]*">(.*?)</tr>', sec, flags=re.S):
        c = {k: v for k, v in re.findall(r'<td class="data-(\w+)"[^>]*>(.*?)</td>', tr, flags=re.S)}
        if "name" not in c:
            continue
        slug = (re.search(r"/equipo/([^/\"]+)/", c["name"]) or [0, ""])[1]
        filas.append({"NombreEquipo": limpio(c["name"]), "URLEscudo": esc_url(slug, escudos), "Slug": slug, "Posicion": num(limpio(c.get("rank"))),
                      "Puntos": num(limpio(c.get("pts"))), "Jugados": num(limpio(c.get("p"))), "PJ": num(limpio(c.get("p"))),
                      "PG": num(limpio(c.get("w"))), "PE": num(limpio(c.get("d"))), "PP": num(limpio(c.get("l"))),
                      "GF": num(limpio(c.get("f"))), "GC": num(limpio(c.get("a")))})
    return filas


def calendario_partidos(sec, anio0, comp_nombre, grupo_id, grupo_nombre, escudos):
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
                "IdEquipoLocal": ident(loc.group(1)), "EquipoLocal": nl, "URLEscudoEquipoLocal": esc_url(loc.group(1), escudos), "SlugLocal": loc.group(1),
                "IdEquipoVisitante": ident(vis.group(1)), "EquipoVisitante": nv, "URLEscudoEquipoVisitante": esc_url(vis.group(1), escudos), "SlugVisitante": vis.group(1),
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


def procesar_grupo(g, comp_nombre, grupo_id, grupo_nombre, escudos):
    if "fal-calendario" not in g:
        raise RuntimeError("falta el calendario")
    clasif = clasificacion(g["fal-inicio"], escudos)
    partidos = calendario_partidos(g["fal-calendario"], temporada_inicio(g["fal-inicio"]), comp_nombre, grupo_id, grupo_nombre, escudos)
    if len(clasif) < 4 or len(partidos) < 4:
        raise RuntimeError(f"datos insuficientes (clasificación {len(clasif)}, partidos {len(partidos)})")
    return clasif, partidos, goleadores(g.get("fal-goleadores", ""))


# ── Escudos: una vez por equipo, desde su página (alt vacío, 80x80). Se guardan en PNG de 96 px ──
DEPURAR = [0]


def datos_de_equipo(slug):
    """Una sola lectura de la página del equipo: escudo (80x80) y estadio/superficie de la sección 'Instalaciones'."""
    h = pedir(f"/equipo/{slug}/")
    sec = re.search(r'id="fa-instalaciones".*?</section>', h, flags=re.S)
    pares = {limpio(k).lower(): limpio(v) for k, v in re.findall(r'fa-club-table__label">(.*?)</th><td[^>]*>(.*?)</td>', sec.group(0), flags=re.S)} if sec else {}
    campo = {"e": pares.get("estadio", "")[:80], "s": pares.get("superficie", "")[:30]}
    if not campo["e"] and DEPURAR[0] < 3 and sec:   # ayuda para ajustar la lectura si la web cambia
        DEPURAR[0] += 1
        print(f"  DEBUG {slug}: {sec.group(0)[:600]}")
    nombre = ""
    m = re.search(r'class="el-image"[^>]*aspect-ratio: 80 / 80;"[^>]*src="([^"]+)"', h) or re.search(r'property="og:image" content="([^"]+)"', h)
    if m:
        url = _html.unescape(m.group(1)).split("?")[0]
        time.sleep(1)
        r = requests.get(url, headers=UA, timeout=40)
        if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
            from PIL import Image
            im = Image.open(io.BytesIO(r.content))
            im.seek(0)
            im = im.convert("RGBA")
            im.thumbnail((96, 96))
            os.makedirs(DIR_ESC, exist_ok=True)
            nombre = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + ".png"
            im.save(os.path.join(DIR_ESC, nombre), "PNG")
    return nombre, campo


UA_WIKI = {"User-Agent": "LigaFutbolPWA/1.0 (https://github.com/nachoam83-lang/LigaFutbol; uso personal sin fines comerciales)"}

# Equipos de Segunda División cuya página en futbolasturiano.es no trae escudo: se toma de Wikipedia (imagen principal del artículo del club).
WIKI_ESCUDOS = {
    "girona-fc": "Girona FC", "rcd-mallorca": "RCD Mallorca", "burgos-cf": "Burgos CF", "sd-eibar": "SD Eibar",
    "cordoba-cf": "Córdoba CF", "ud-las-palmas": "UD Las Palmas", "real-valladolid-cf": "Real Valladolid", "cd-tenerife": "CD Tenerife",
    "cd-eldense": "CD Eldense", "cd-leganes": "CD Leganés", "albacete-balompie": "Albacete Balompié", "real-sociedad-b": "Real Sociedad",
    "cadiz-cf": "Cádiz CF", "ad-ceuta-fc": "AD Ceuta FC",
    # Primera/Segunda/Tercera RFEF y otros clubes con artículo propio (los filiales usan el escudo del primer equipo)
    "ad-merida": "AD Mérida", "arenas-club": "Arenas Club de Getxo", "arosa-sc": "Arosa SC", "athletic-club-b": "Athletic Bilbao",
    "barakaldo-cf": "Barakaldo CF", "bergantinos-cf": "Bergantiños FC", "cd-coria": "CD Coria", "cd-mirandes": "CD Mirandés",
    "coruxo-fc": "Coruxo FC", "cp-cacereno": "CP Cacereño", "cultural-leonesa": "Cultural y Deportiva Leonesa",
    "dep-alaves-b": "Deportivo Alavés", "rc-deportivo-fabril-2": "Deportivo Fabril", "sd-gernika": "SD Gernika Club",
    "sestao-river": "Sestao River Club", "ourense-cf": "Ourense CF", "pontevedra-cf": "Pontevedra CF",
    "racing-club-de-ferrol": "Racing de Ferrol", "real-union-club": "Real Unión", "rs-gimnastica-de-torrelavega": "Gimnástica de Torrelavega",
    "sd-compostela": "SD Compostela", "sd-eibar-b": "SD Eibar", "ud-logrones": "UD Logroñés", "ud-ourense-2": "UD Ourense",
    "unionistas-de-salamanca-cf": "Unionistas de Salamanca CF", "zamora-cf": "Zamora CF", "club-portugalete": "Club Portugalete",
}


def escudo_wikipedia(titulo):
    """Devuelve el nombre de archivo del escudo bajado de Wikipedia, o '' si la imagen principal no parece un escudo."""
    time.sleep(2)
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA_WIKI, timeout=40, params={
        "action": "query", "format": "json", "redirects": 1, "titles": titulo,
        "prop": "pageimages", "piprop": "thumbnail|name", "pithumbsize": 256})
    if r.status_code != 200:
        print(f"  ⚠️ wikipedia HTTP {r.status_code}: {r.text[:120]}")
        return ""
    pag = next(iter(r.json()["query"]["pages"].values()))
    nombre_img, url = pag.get("pageimage", ""), (pag.get("thumbnail") or {}).get("source", "")
    if not url:   # alternativa: resumen REST de la página
        time.sleep(2)
        r2 = requests.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + requests.utils.quote(titulo.replace(" ", "_")), headers=UA_WIKI, timeout=40)
        if r2.status_code == 200:
            j = r2.json()
            url = (j.get("thumbnail") or {}).get("source", "")
            nombre_img = url.rsplit("/", 1)[-1]
        else:
            print(f"  ⚠️ REST {r2.status_code}; API: {str(pag)[:200]}")
    if not url:
        print(f"  ℹ️ sin imagen: {str(pag)[:160]}")
    print(f"  🔎 {titulo}: {nombre_img or '-'}")
    if not url or not re.search(r"\.(svg|png)", nombre_img, re.I):   # la imagen principal del artículo de un club en Wikipedia es su escudo
        return ""
    time.sleep(2)
    r = requests.get(url, headers=UA_WIKI, timeout=40)
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
        print(f"  ⚠️ imagen wikipedia HTTP {r.status_code}")
        return ""
    from PIL import Image
    im = Image.open(io.BytesIO(r.content))
    im.seek(0)
    im = im.convert("RGBA")
    im.thumbnail((96, 96))
    os.makedirs(DIR_ESC, exist_ok=True)
    nombre = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + ".png"
    im.save(os.path.join(DIR_ESC, nombre), "PNG")
    return nombre


def cargar_json(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def completar_equipos(slugs, escudos, campos):
    """Visita las páginas de los equipos a los que aún falta escudo o campo (máximo MAX_ESCUDOS_POR_VUELTA por ejecución)."""
    pendientes = [s for s in sorted(slugs) if s and (s not in escudos or s not in campos or (not campos[s].get("e") and campos[s].get("t", 0) < 2))]
    print(f"🛡️ Equipos por completar: {len(pendientes)} (hoy se miran {min(len(pendientes), MAX_ESCUDOS_POR_VUELTA)})")
    for n, slug in enumerate(pendientes[:MAX_ESCUDOS_POR_VUELTA]):
        try:
            intentos = campos.get(slug, {}).get("t", 0) + 1
            escudos[slug], campos[slug] = datos_de_equipo(slug)
            campos[slug]["t"] = intentos
            if n < 3:
                print(f"  · {slug}: escudo={escudos[slug] or '-'} campo={campos[slug]}")
        except Exception as e:
            print(f"  ⚠️ {slug}: {str(e)[:120]}")


# Municipio de los equipos de fuera de Asturias (o de Asturias con campo ambiguo): evita que el mapa busque "Pasarón" en cualquier sitio de España
MUNICIPIO = {
    "cd-castellon": "Castellón de la Plana", "ud-almeria-2": "Almería", "granada-cf": "Granada", "girona-fc": "Girona", "rcd-mallorca": "Palma de Mallorca",
    "burgos-cf": "Burgos", "sd-eibar": "Eibar", "cordoba-cf": "Córdoba", "ud-las-palmas": "Las Palmas de Gran Canaria", "real-valladolid-cf": "Valladolid",
    "real-oviedo": "Oviedo, Asturias", "real-sporting": "Gijón, Asturias", "cd-tenerife": "Santa Cruz de Tenerife", "ce-sabadell-fc": "Sabadell", "cd-eldense": "Elda, Alicante",
    "fc-andorra": "Encamp, Andorra", "cd-leganes": "Leganés, Madrid", "albacete-balompie": "Albacete", "rc-celta-fortuna": "Vigo", "real-sociedad-b": "San Sebastián",
    "cadiz-cf": "Cádiz", "ad-ceuta-fc": "Ceuta", "cd-lugo": "Lugo", "ud-logrones": "Logroño", "athletic-club-b": "Lezama, Bizkaia", "real-aviles-industrial": "Avilés, Asturias",
    "ad-merida": "Mérida, Badajoz", "real-union-club": "Irún", "cd-mirandes": "Miranda de Ebro", "pontevedra-cf": "Pontevedra", "cd-extremadura": "Almendralejo, Badajoz",
    "sd-ponferradina": "Ponferrada", "racing-club-de-ferrol": "Ferrol", "barakaldo-cf": "Barakaldo", "cultural-leonesa": "León", "zamora-cf": "Zamora", "cp-cacereno": "Cáceres",
    "cd-coria": "Coria, Cáceres", "unionistas-de-salamanca-cf": "Salamanca", "rc-deportivo-fabril-2": "Abegondo, A Coruña", "arenas-club": "Getxo", "ud-ourense-2": "Ourense",
    "sestao-river": "Sestao", "dep-alaves-b": "Vitoria-Gasteiz", "sd-eibar-b": "Eibar", "real-oviedo-vetusta": "Oviedo, Asturias", "sd-compostela": "Santiago de Compostela",
    "club-portugalete": "Portugalete", "bergantinos-cf": "Carballo, A Coruña", "cd-basconia": "Basauri", "coruxo-fc": "Vigo", "ourense-cf": "Ourense", "sd-amorebieta": "Amorebieta-Etxano",
    "sd-gernika": "Gernika-Lumo", "rayo-cantabria": "Santander", "ud-llanera": "Llanera, Asturias", "arosa-sc": "Vilagarcía de Arousa", "rs-gimnastica-de-torrelavega": "Torrelavega",
    "club-marino-de-luanco": "Luanco, Asturias", "atletico-astorga-fc": "Astorga, León",
}
PROFESIONALES = {s for s in list(MUNICIPIO)[:23]} | {"cd-lugo", "ud-logrones", "athletic-club-b", "ad-merida", "real-union-club", "cd-mirandes", "pontevedra-cf", "cd-extremadura",
    "sd-ponferradina", "racing-club-de-ferrol", "barakaldo-cf", "cultural-leonesa", "zamora-cf", "cp-cacereno", "unionistas-de-salamanca-cf"}


# Localidad de campos de Asturias confirmada en vivirasturias.com (docs/asturias_busqueda_internet.csv). Se usa si el equipo no tiene MUNICIPIO propio.
LOCALIDAD_CAMPO = {
    "Mareo": "Leorio, Gijón", "El Sotón": "La Pola, Lena", "Municipal de Nava": "Nava", "Les Caleyes": "Villaviciosa", "Hermanos Antuña": "Mieres",
    "Covadonga": "Gijón", "Colegio Inmaculada": "Gijón", "Alejandro Ortea": "Noreña", "El Candín": "Tuilla, Langreo", "El Florán": "Samartín, San Martín del Rey Aurelio",
    "Hermanos Llana": "Oviedo", "Fumea – Lolo Rodríguez": "Olloniego, Oviedo", "Municipal de Arriondas": "Les Arriondes, Parres", "El Naranco": "Lillo, Oviedo",
    "Llaviada": "Boal", "El campón": "Puerto de Vega, Navia", "El Pardo": "Navia", "Coaña": "Coaña", "El Este": "El Franco", "El Zaguán": "Salas",
    "El Soutón": "Vegadeo", "A Xungueira": "Tapia de Casariego", "Nuevo Ranón": "La Espina, Salas", "Alfredo Gómez": "Caborana, Aller", "Balbín": "Luanco, Gozón",
    "La Brañona": "Panes, Peñamellera Baja", "La Cueva": "Infiesto, Piloña", "La Peña": "Colombres, Ribadedeva", "Oreyana": "Ribadesella",
    "Nuevo Santa Cruz": "Cangas de Onís", "San José": "Llanes", "Santianes": "Colunga",
}

def aplicar_campo(p, campos, zona):
    slug = p.get("SlugLocal")
    c = (campos.get(slug) or {}).get("e", "")
    muni = MUNICIPIO.get(slug)
    zona = (muni if muni and "Andorra" in muni else f"{muni}, España") if muni else zona
    if not muni and c in LOCALIDAD_CAMPO:
        zona = f"{LOCALIDAD_CAMPO[c]}, Asturias, España"
    d = c
    if c and slug in PROFESIONALES and not re.search(r"estadio|stadium|ciudad|campo|complejo|instalaciones|municipal", c, re.I):
        d = "Estadio " + c
    p["Campo"] = c
    p["CampoJuego"] = {"Nombre": c, "Direccion": d, "CP": "", "Municipio": zona if c else ""}


def main():
    previo = {}
    try:
        with open(ARCH, encoding="utf-8") as f:
            previo = json.load(f)
    except Exception:
        pass
    escudos, campos = cargar_json(ARCH_ESC), cargar_json(ARCH_CAMPOS)
    out = {"generado": datetime.now().isoformat(timespec="seconds"), "competiciones": [], "equipos": {},
           "calendario": {}, "resultados": {}, "clasificacion": {}, "goleadores": {}}
    fallos = 0
    slugs = set()
    paginas = {}
    for comp_id, comp_nombre, ruta in COMPETICIONES:
        try:
            paginas[comp_id] = grupos_pagina(pedir(ruta))
        except Exception as e:
            paginas[comp_id] = None
            print(f"⚠️ {comp_nombre}: {e}")
    for comp_id, comp_nombre, ruta in COMPETICIONES:
        grupos = paginas.get(comp_id)
        comp = {"Id": comp_id, "IdCategoria": 0, "Nombre": comp_nombre, "Grupos": []}
        if grupos is None:   # la página falló: se conserva lo último bueno
            fallos += 1
            ant = next((c for c in previo.get("competiciones", []) if c["Id"] == comp_id), None)
            if ant:
                out["competiciones"].append(ant)
                for g in ant.get("Grupos", []):
                    clave = f"{ID_DEPORTE}_{comp_id}_0_{g['Id']}"
                    for k in ("calendario", "resultados", "clasificacion", "goleadores"):
                        if clave in previo.get(k, {}):
                            out[k][clave] = previo[k][clave]
                    if str(g["Id"]) in previo.get("equipos", {}):
                        out["equipos"][str(g["Id"])] = previo["equipos"][str(g["Id"])]
            continue
        for n, (nombre_g, sec, cap) in enumerate(grupos, 1):
            gid = comp_id * 10 + n
            clave = f"{ID_DEPORTE}_{comp_id}_0_{gid}"
            try:
                clasif, partidos, gol = procesar_grupo(sec, comp_nombre, gid, nombre_g, escudos)
                for c in clasif:
                    slugs.add(c["Slug"])
                out["calendario"][clave], out["resultados"][clave] = armar_calendario(partidos), partidos
                out["clasificacion"][clave], out["goleadores"][clave] = clasif, gol
                out["equipos"][str(gid)] = [{"n": c["NombreEquipo"], "e": c["URLEscudo"]} for c in clasif]
                comp["Grupos"].append({"Id": gid, "Nombre": nombre_g})
                print(f"✔ {clave} ({cap}): {len(partidos)} partidos, {len(clasif)} equipos, {len(gol)} goleadores")
            except Exception as e:
                fallos += 1
                print(f"⚠️ {clave}: {e}\n" + "".join(traceback.format_exc().splitlines(keepends=True)[-4:]))
                for k in ("calendario", "resultados", "clasificacion", "goleadores"):
                    if clave in previo.get(k, {}):
                        out[k][clave] = previo[k][clave]
                if str(gid) in previo.get("equipos", {}):
                    out["equipos"][str(gid)] = previo["equipos"][str(gid)]
                comp["Grupos"].append({"Id": gid, "Nombre": nombre_g})
        out["competiciones"].append(comp)
    if not out["resultados"]:
        print("❌ Todo falló; no se sobrescribe el archivo.")
        return 1
    # Escudos: se resuelven los que faltan y se vuelve a pintar la URL en lo ya extraído
    try:
        completar_equipos(slugs, escudos, campos)
        for slug, titulo in WIKI_ESCUDOS.items():
            if slug in slugs and not escudos.get(slug):
                try:
                    escudos[slug] = escudo_wikipedia(titulo)
                except Exception as e:
                    print(f"  ⚠️ wiki {slug}: {str(e)[:120]}")
        with open(ARCH_ESC, "w", encoding="utf-8") as f:
            json.dump(escudos, f, ensure_ascii=False, indent=0, sort_keys=True)
        with open(ARCH_CAMPOS, "w", encoding="utf-8") as f:
            json.dump(campos, f, ensure_ascii=False, indent=0, sort_keys=True)
        for clave, filas in out["clasificacion"].items():
            for c in filas:
                if c.get("Slug") is not None:
                    c["URLEscudo"] = esc_url(c["Slug"], escudos)
        for clave, lista in out["resultados"].items():
            for p in lista:
                p["URLEscudoEquipoLocal"] = esc_url(p.get("SlugLocal"), escudos)
                p["URLEscudoEquipoVisitante"] = esc_url(p.get("SlugVisitante"), escudos)
                aplicar_campo(p, campos, ZONA.get(int(clave.split("_")[1]), "España"))
        for gid, lista in out["equipos"].items():
            for e in lista:
                e["e"] = esc_url_por_nombre(e["n"], next((f for k, f in out["clasificacion"].items() if k.endswith("_" + gid)), []), escudos)
        for k in out["calendario"]:   # el calendario resumido lleva copias de los partidos
            res = out["resultados"].get(k, [])
            if res:
                out["calendario"][k] = armar_calendario(res)
    except Exception as e:
        print(f"⚠️ escudos: {e}")
    clave_cmp = lambda d: json.dumps({k: v for k, v in d.items() if k != "generado"}, ensure_ascii=False, separators=(",", ":"))
    if clave_cmp(out) == clave_cmp(previo):
        print("ℹ️ Sin cambios.")
        return 0
    with open(ARCH, "w", encoding="utf-8") as f:
        f.write(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(f"✅ {ARCH} escrito ({len(out['resultados'])} grupos)")
    return 0


def esc_url_por_nombre(nombre, clasif, escudos):
    for c in clasif:
        if c["NombreEquipo"] == nombre:
            return esc_url(c.get("Slug"), escudos)
    return ""


if __name__ == "__main__":
    sys.exit(main())
