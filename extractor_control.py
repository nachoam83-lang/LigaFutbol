"""Controles de calidad de los datos, comunes a todos los extractores.

  python extractor_control.py verificar <archivo> <tipo>
      Comprueba que el archivo recién generado es válido y que no ha perdido de golpe gran parte de los datos
      respecto a la versión subida a GitHub (HEAD). Si falla, restaura la versión anterior y sale con código 1.
      Tipos: liga | canal | rffm | catalogo | asturias
      Para aceptar un cambio legítimo (p. ej. nueva temporada): variable de entorno FORZAR=1.

  python extractor_control.py backup <archivo> <backup> <tipo> [dias]
      Crea o renueva la copia de seguridad (por defecto cada 1 día) solo si el archivo es válido.

El nombre empieza por «extractor» para que Render NO reconstruya la app al cambiarlo (Build Filters).
"""
import json
import os
import subprocess
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

MINIMO = 0.7   # se rechaza si quedan menos del 70 % de partidos o de grupos que en la versión anterior


def _cargar(texto):
    try:
        return json.loads(texto)
    except Exception:
        return None


def _git_head(archivo):
    r = subprocess.run(["git", "show", f"HEAD:{archivo}"], capture_output=True, text=True, check=False)
    return _cargar(r.stdout) if r.returncode == 0 and r.stdout.strip() else None


def _resumen(d, tipo):
    """(grupos, partidos) de un archivo de datos; None si la estructura no es la esperada."""
    if not isinstance(d, dict):
        return None
    if tipo == "canal":
        p = d.get("partidos")
        return (len(d.get("clasificacion") or {}), len(p)) if isinstance(p, list) else None
    if tipo == "catalogo":
        c = d.get("competiciones")
        return (len(d.get("equipos") or {}), len(c)) if isinstance(c, list) else None
    res = d.get("resultados")
    if not isinstance(res, dict):
        return None
    if tipo == "liga" and not d.get("competiciones"):
        return None
    return len(res), sum(len(v) for v in res.values() if isinstance(v, list))


def validar(archivo, tipo):
    """Devuelve (ok, mensaje)."""
    try:
        with open(archivo, encoding="utf-8") as f:
            nuevo = json.load(f)
    except Exception as e:
        return False, f"{archivo} no se puede leer: {type(e).__name__}"
    n = _resumen(nuevo, tipo)
    if n is None or n[1] == 0:
        return False, f"{archivo} está vacío o con estructura incorrecta"
    ant = _resumen(_git_head(archivo), tipo)
    if ant and ant[1] > 0:
        if n[0] < ant[0] * MINIMO or n[1] < ant[1] * MINIMO:
            return False, (f"{archivo} ha perdido datos: antes {ant[0]} grupos / {ant[1]} elementos, "
                           f"ahora {n[0]} / {n[1]} (mínimo aceptado {int(MINIMO * 100)} %)")
    return True, f"{archivo} correcto ({n[0]} grupos, {n[1]} elementos)"


def restaurar(archivo):
    r = subprocess.run(["git", "checkout", "HEAD", "--", archivo], capture_output=True, text=True, check=False)
    return r.returncode == 0


def verificar(archivo, tipo):
    ok, msg = validar(archivo, tipo)
    if ok:
        print("✅", msg)
        return 0
    if os.getenv("FORZAR") == "1":
        print(f"⚠️ FORZAR=1: se acepta aunque falle la comprobación ({msg})")
        return 0
    restaurado = restaurar(archivo)
    print(f"::error::Datos rechazados: {msg}. {'Se ha restaurado la versión anterior.' if restaurado else 'No se pudo restaurar.'} "
          f"Si el cambio es legítimo, relanza el workflow a mano marcando «Forzar».")
    return 1


def backup(archivo, destino, tipo, dias=1):
    ok, msg = validar(archivo, tipo)
    if not ok:
        print(f"ℹ️ Sin backup: {msg}")
        return 0
    hoy = datetime.now(ZoneInfo("Europe/Madrid")).date()
    previo = None
    if os.path.exists(destino):
        try:
            with open(destino, encoding="utf-8") as f:
                previo = json.load(f).get("_backup_fecha")
        except Exception:
            previo = None
    if previo:
        try:
            if (hoy - date.fromisoformat(previo)).days < dias:
                print(f"ℹ️ Backup {destino} al día ({previo}).")
                return 0
        except ValueError:
            pass
    with open(archivo, encoding="utf-8") as f:
        datos = json.load(f)
    datos["_backup_fecha"] = hoy.isoformat()
    with open(destino, "w", encoding="utf-8") as f:
        f.write(json.dumps(datos, ensure_ascii=False, separators=(",", ":")))
    print(f"📦 Backup {destino} actualizado ({hoy}).")
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 3 and a[0] == "verificar":
        sys.exit(verificar(a[1], a[2]))
    if len(a) >= 4 and a[0] == "backup":
        sys.exit(backup(a[1], a[2], a[3], int(a[4]) if len(a) > 4 else 1))
    print(__doc__)
    sys.exit(2)
