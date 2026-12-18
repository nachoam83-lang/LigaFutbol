from fastapi import FastAPI, HTTPException, Response, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from datetime import datetime, timedelta, timezone
from pydantic import BaseModel
import json
import hmac
import os
import base64
import urllib.request
import urllib.error
import urllib.parse
import threading
import time
import gzip
import html
import hashlib
import re
import tempfile

app = FastAPI(title="API Liga Fútbol Sala")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"])
app.mount("/static", StaticFiles(directory="static"), name="static")

# 1. Lista global en la memoria del servidor para guardar los pendientes de la PWA
SOLICITUDES_PENDIENTES = []
_AVISO_SEQ = 0                    # contador de IDs: nunca se repite, aunque se borren avisos
MAX_PENDIENTES = 50               # tope de avisos en memoria (la ruta de solicitud es pública)

class SolicitudBorrado(BaseModel):
    equipo: str
    motivo: str = ""

# ─── MODO ADMINISTRADOR: PENDIENTES TELEGRAM / PWA ───
@app.get("/api/admin/pendientes")
def verificar_pendientes(request: Request):
    _exigir_admin(request)
    try:
        return {"total": len(SOLICITUDES_PENDIENTES), "avisos": SOLICITUDES_PENDIENTES}
    except Exception as e:
        return {"total": 0, "avisos": []}

# ─── 1. SOLICITAR BORRADO (Unificado: Alimenta la PWA y avisa a Telegram) ───
@app.post("/api/solicitar-borrado")
async def post_solicitar_borrado(req: SolicitudBorrado):
    global _AVISO_SEQ
    equipo_val = req.equipo.strip()
    motivo_val = req.motivo.strip()[:500] or "Sin motivo"
    if not equipo_val or len(equipo_val) > 200:
        raise HTTPException(status_code=400, detail="Equipo no válido")
    if len(SOLICITUDES_PENDIENTES) >= MAX_PENDIENTES:
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes pendientes")
    try:
        # A. Guardar en la lista global para que aparezca en el banner de la PWA
        _AVISO_SEQ += 1
        nuevo_aviso = {
            "id": _AVISO_SEQ,
            "detalles": {"equipo": equipo_val, "motivo": motivo_val},
            "fecha": str(datetime.now())
        }
        SOLICITUDES_PENDIENTES.append(nuevo_aviso)

        # B. Enviar notificación al chat de Telegram del administrador
        tg_token = os.getenv("TELEGRAM_TOKEN")
        tg_chat = os.getenv("TELEGRAM_CHAT_ID")

        if tg_token and tg_chat:
            equipo_seguro = html.escape(equipo_val)
            motivo_seguro = html.escape(motivo_val)
            texto = f"⚠️ <b>SOLICITUD DE BORRADO</b>\n\n<b>Equipo:</b> {equipo_seguro}\n<b>Motivo:</b> {motivo_seguro}"

            equipo_hash = hashlib.md5(equipo_val.encode('utf-8')).hexdigest()[:16]

            keyboard = {
                "inline_keyboard": [[
                    {"text": "✅ Aprobar borrado", "callback_data": f"del|{equipo_hash}"},
                    {"text": "❌ Ignorar", "callback_data": "ignore"}
                ]]
            }

            url = f"https://api.telegram.org/bot{tg_token}/sendMessage"
            data = json.dumps({
                "chat_id": tg_chat,
                "text": texto,
                "parse_mode": "HTML",
                "reply_markup": keyboard
            }).encode('utf-8')

            req_tg = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
            try:
                urllib.request.urlopen(req_tg, timeout=10)
            except Exception as e:
                print(f"Aviso: No se pudo enviar a Telegram, pero se guardó en la PWA: {type(e).__name__}")

        return {"status": "ok", "mensaje": "Solicitud guardada en pendientes y enviada a Telegram"}
    except Exception as e:
        print(f"Error en solicitar-borrado: {e}")
        raise HTTPException(status_code=500, detail="Error interno")

# ─── 2. RESOLVER O BORRAR UN AVISO PENDIENTE DESDE LA PWA ───
@app.post("/api/admin/resolver/{aviso_id}")
async def resolver_aviso(aviso_id: str, request: Request):
    global SOLICITUDES_PENDIENTES
    _exigir_admin(request)
    try:
        body = await request.json()
        accion = body.get("accion", "rechazar")
    except Exception:
        accion = "rechazar"

    aviso_encontrado = None
    for aviso in SOLICITUDES_PENDIENTES:
        if str(aviso.get("id")) == str(aviso_id):
            aviso_encontrado = aviso
            break

    # Si se aprueba desde la PWA, borramos el grupo de GitHub (grupos.json) igual que en Telegram
    if aviso_encontrado and accion == "aprobar":
        detalles = aviso_encontrado.get("detalles", {})
        nombre_equipo = detalles.get("equipo")
        if nombre_equipo:
            with github_lock:
                grupos, sha = leer_grupos()
                if nombre_equipo in grupos:
                    del grupos[nombre_equipo]
                    guardar_grupos(grupos, sha)

    # Eliminar el aviso de la lista global usando conversión segura a string
    SOLICITUDES_PENDIENTES = [
        aviso for aviso in SOLICITUDES_PENDIENTES 
        if str(aviso.get("id")) != str(aviso_id)
    ]
    
    return {"status": "success", "total_restantes": len(SOLICITUDES_PENDIENTES)}

# ─── 3. LIMPIAR TODOS LOS PENDIENTES ───
@app.post("/api/admin/limpiar")
def limpiar_pendientes(request: Request):
    global SOLICITUDES_PENDIENTES
    _exigir_admin(request)
    SOLICITUDES_PENDIENTES = []
    return {"status": "success"}

# ─── CONFIGURACIÓN GITHUB ───
GITHUB_REPO = "nachoam83-lang/LigaFutbol"
GITHUB_FILE = "static/grupos.json"
GITHUB_BRANCH = "main"
github_lock = threading.Lock()

_RE_ENLACE_WHATSAPP = re.compile(r"^https://chat\.whatsapp\.com/([A-Za-z0-9_-]{15,40})(?:\?\S*)?$")

def normalizar_enlace_whatsapp(url):
    """Devuelve el enlace canónico https://chat.whatsapp.com/CODIGO o None si no es un enlace de invitación válido.
    Antes bastaba con que el texto contuviera 'chat.whatsapp.com', así que se colaban enlaces a otras webs."""
    m = _RE_ENLACE_WHATSAPP.match((url or "").strip())
    return f"https://chat.whatsapp.com/{m.group(1)}" if m else None

class SolicitudGrupo(BaseModel):
    equipo: str
    url: str

def _github_api(method, path, data=None):
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        raise HTTPException(status_code=500, detail="Falta GITHUB_TOKEN en Render")
    
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{path}"
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "LigaFutbol-App"
    }
    
    req = urllib.request.Request(url, method=method, headers=headers)
    if data:
        req.add_header('Content-Type', 'application/json')
        req.data = json.dumps(data).encode('utf-8')
        
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        if e.code == 409: raise HTTPException(status_code=409, detail="Conflicto de versión en GitHub")
        raise HTTPException(status_code=e.code, detail=f"Error de GitHub: {e.reason}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error de red: {str(e)}")

def leer_grupos():
    try:
        res = _github_api("GET", GITHUB_FILE)
        if res and "content" in res:
            contenido = base64.b64decode(res["content"]).decode('utf-8')
            return json.loads(contenido), res["sha"]
    except Exception as e:
        print(f"⚠️ Fallo al leer de GitHub, usando local: {e}")
    
    if os.path.exists(GITHUB_FILE):
        try:
            with open(GITHUB_FILE, "r", encoding="utf-8") as f:
                return json.load(f), None
        except Exception: pass
        
    return {}, None

def guardar_grupos(grupos, sha_actual):
    contenido_str = json.dumps(grupos, ensure_ascii=False, indent=2)
    os.makedirs(os.path.dirname(GITHUB_FILE), exist_ok=True)
    with open(GITHUB_FILE, "w", encoding="utf-8") as f:
        f.write(contenido_str)

    try:
        contenido_b64 = base64.b64encode(contenido_str.encode('utf-8')).decode('utf-8')
        data = {
            "message": "Actualizar grupo de WhatsApp vía App",
            "content": contenido_b64,
            "branch": GITHUB_BRANCH
        }
        if sha_actual:
            data["sha"] = sha_actual
            
        _github_api("PUT", GITHUB_FILE, data)
        return True
    except Exception as e:
        print(f"❌ Error guardando en GitHub: {e}")
        return False

# ─── FUNCIONES AUXILIARES TELEGRAM ───
def _tg_answer(token, cb_id, text):
    url = f"https://api.telegram.org/bot{token}/answerCallbackQuery"
    data = json.dumps({"callback_query_id": cb_id, "text": text}).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    try: urllib.request.urlopen(req, timeout=10)
    except Exception: pass

def _tg_edit(token, chat_id, msg_id, text):
    url = f"https://api.telegram.org/bot{token}/editMessageText"
    data = json.dumps({"chat_id": chat_id, "message_id": msg_id, "text": text, "parse_mode": "HTML"}).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
    try: urllib.request.urlopen(req, timeout=10)
    except Exception: pass

# ─── ENDPOINTS GRUPOS Y TELEGRAM ───
@app.get("/api/grupos_whatsapp")
def get_grupos_whatsapp():
    grupos, _ = leer_grupos()
    return grupos

@app.post("/api/solicitar-grupo")
def post_solicitar_grupo(req: SolicitudGrupo):
    url_limpia = normalizar_enlace_whatsapp(req.url)
    if not url_limpia:
        raise HTTPException(status_code=400, detail="Enlace de WhatsApp no válido")
    if not req.equipo.strip() or len(req.equipo) > 200:
        raise HTTPException(status_code=400, detail="Equipo no válido")

    with github_lock:
        grupos, sha = leer_grupos()
        if req.equipo in grupos:
            raise HTTPException(status_code=409, detail="Este equipo ya tiene un grupo asignado")
        grupos[req.equipo] = url_limpia
        exito = guardar_grupos(grupos, sha)
        if not exito:
            return {"status": "warning", "mensaje": "Guardado localmente, pero falló en GitHub"}
        return {"status": "ok", "mensaje": "Grupo guardado correctamente"}

def _tg_secreto(tg_token):
    # Secreto derivado del token del bot: no hace falta ninguna variable nueva en Render.
    return hashlib.sha256(("webhook|" + (tg_token or "")).encode("utf-8")).hexdigest()[:32]

@app.post("/api/telegram-webhook")
async def telegram_webhook(request: Request):
    tg_token = os.getenv("TELEGRAM_TOKEN")
    if request.headers.get("x-telegram-bot-api-secret-token") != _tg_secreto(tg_token):
        raise HTTPException(status_code=403, detail="No autorizado")
    try:
        data = await request.json()
        if "callback_query" in data:
            cb = data["callback_query"]
            cb_id = cb["id"]
            cb_data = cb["data"]
            msg_id = cb["message"]["message_id"]
            chat_id = cb["message"]["chat"]["id"]

            if cb_data.startswith("del|"):
                equipo_hash = cb_data.split("|", 1)[1]
                equipo_encontrado = None
                
                with github_lock:
                    grupos, sha = leer_grupos()
                    for k in list(grupos.keys()):
                        if hashlib.md5(k.encode('utf-8')).hexdigest()[:16] == equipo_hash:
                            equipo_encontrado = k
                            del grupos[k]
                            guardar_grupos(grupos, sha)
                            break
                
                if equipo_encontrado:
                    _tg_answer(tg_token, cb_id, "✅ Grupo eliminado")
                    _tg_edit(tg_token, chat_id, msg_id, f"✅ <b>BORRADO APROBADO</b>\nEquipo: {html.escape(equipo_encontrado)}")
                else:
                    _tg_answer(tg_token, cb_id, "⚠️ El grupo ya no existía")
                    _tg_edit(tg_token, chat_id, msg_id, "⚠️ <b>El grupo ya había sido eliminado</b>")
                
            elif cb_data == "ignore":
                _tg_answer(tg_token, cb_id, "❌ Operación cancelada")
                _tg_edit(tg_token, chat_id, msg_id, "❌ <b>Borrado ignorado</b>")
                
        return {"ok": True}
    except Exception as e:
        print(f"Error en webhook: {e}")
        return {"ok": False}

@app.get("/api/setup-webhook")
def setup_webhook(request: Request, pin: str = ""):
    """Registra el webhook de Telegram. Solo administrador (cabecera X-Admin-Pin o ?pin=) y siempre con la URL pública fija,
    nunca con la cabecera Host de la petición (permitía redirigir el webhook a otro servidor)."""
    if not _pin_valido(request.headers.get("x-admin-pin", "") or pin):
        raise HTTPException(status_code=403, detail="Solo administrador")
    tg_token = os.getenv("TELEGRAM_TOKEN")
    if not tg_token: return {"error": "Falta TELEGRAM_TOKEN"}

    base = (os.getenv("RENDER_EXTERNAL_URL") or "https://ligapsj.onrender.com").rstrip("/")
    webhook_url = f"{base}/api/telegram-webhook"

    url = ("https://api.telegram.org/bot" + tg_token + "/setWebhook?url=" + urllib.parse.quote(webhook_url, safe="")
           + "&secret_token=" + _tg_secreto(tg_token))
    try:
        with urllib.request.urlopen(url, timeout=10) as res:
            return {"status": "ok", "webhook_url": webhook_url, "respuesta": json.loads(res.read().decode('utf-8'))}
    except Exception as e:
        return {"error": type(e).__name__}

# ─── LÓGICA DE DATOS ORIGINAL ───
@app.get("/ping")
def ping():
    return Response(content="OK", media_type="text/plain")

_RE_CACHE_SW = re.compile(r"const CACHE_NAME = '[^']*';")

@app.get("/sw.js")
def service_worker():
    # Se sirve desde la raíz para que su ámbito cubra toda la app (necesario para las notificaciones push).
    # El nombre de la caché lleva un resumen del contenido de la app: cada despliegue renueva la caché sin tener que editar la versión a mano.
    try:
        with open("static/sw.js", "r", encoding="utf-8") as f: sw = f.read()
        with open("static/index.html", "rb") as f: h = hashlib.sha1(f.read() + sw.encode("utf-8")).hexdigest()[:10]
        sw = _RE_CACHE_SW.sub(f"const CACHE_NAME = 'liga-futbol-{h}';", sw, count=1)
        return Response(content=sw, media_type="application/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})
    except Exception:
        return FileResponse("static/sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/")
def read_index():
    return FileResponse("static/index.html")

# ─── CARGA DE DATOS: GitHub (raw) con respaldo local ───
# Los JSON de datos se leen de GitHub, así que actualizarlos NO requiere redesplegar en Render
# (se pueden ignorar en Render > Settings > Build & Deploy > Build Filters).
# Orden de preferencia: GitHub (main) -> última copia buena en memoria -> GitHub (backup)
#                       -> archivo local (main) -> archivo local (backup).
# Variables de entorno opcionales en Render:
#   DATOS_DESDE_GITHUB=0        desactiva GitHub y usa solo los archivos locales (marcha atrás sin tocar código)
#   DATOS_TTL_SEGUNDOS=300      cada cuánto se comprueba si hay datos nuevos (por defecto 5 min)
RAW_BASE = f"https://raw.githubusercontent.com/{GITHUB_REPO}/{GITHUB_BRANCH}/"
DATOS_DESDE_GITHUB = os.getenv("DATOS_DESDE_GITHUB", "1") != "0"
try:
    DATOS_TTL = max(30, int(os.getenv("DATOS_TTL_SEGUNDOS", "300")))
except ValueError:
    DATOS_TTL = 300
DATOS_REINTENTO = 60              # tras un fallo de red, no se vuelve a intentar hasta pasados estos segundos
DATOS_TIMEOUT = 10                # segundos de espera máxima por operación de red
DATOS_MAX_BYTES = 80 * 1024 * 1024
_SIN_CAMBIOS = object()

def _descargar_json(archivo, etag=None):
    """Descarga un JSON de GitHub raw. Devuelve (datos, etag) o _SIN_CAMBIOS si el servidor responde 304."""
    token = os.getenv("GITHUB_TOKEN")
    for con_token in ((False, True) if token else (False,)):
        cabeceras = {"User-Agent": "LigaFutbol-App", "Accept-Encoding": "gzip", "Cache-Control": "no-cache"}
        if etag: cabeceras["If-None-Match"] = etag
        if con_token: cabeceras["Authorization"] = f"token {token}"     # solo si el repo pasa a ser privado
        req = urllib.request.Request(RAW_BASE + archivo, headers=cabeceras)
        try:
            with urllib.request.urlopen(req, timeout=DATOS_TIMEOUT) as resp:
                crudo = resp.read(DATOS_MAX_BYTES + 1)
                if len(crudo) > DATOS_MAX_BYTES: raise ValueError("archivo demasiado grande")
                if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                    crudo = gzip.decompress(crudo)
                return json.loads(crudo), resp.headers.get("ETag")
        except urllib.error.HTTPError as e:
            if e.code == 304: return _SIN_CAMBIOS
            if e.code in (401, 403, 404) and not con_token and token: continue
            raise

def _leer_json_local(archivo):
    try:
        if os.path.exists(archivo):
            with open(archivo, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"⚠️ No se pudo leer {archivo}: {e}")
    return None

class _FuenteDatos:
    def __init__(self, archivo, backup, valido, vacio):
        self.archivo, self.backup, self.valido, self.vacio = archivo, backup, valido, vacio
        self.datos = None
        self.origen = "ninguno"
        self.etag_visto = None          # ETag del último contenido recibido de GitHub (válido o no)
        self.ts = 0.0                   # cuándo se comprobó por última vez
        self.ultima_descarga = None
        self.error = None
        self.lock = threading.Lock()

    def obtener(self):
        ahora = time.time()
        if self.datos is not None and ahora - self.ts < DATOS_TTL:
            return self.datos
        # Si otro hilo ya está refrescando y hay datos, se sirven los actuales sin esperar
        if not self.lock.acquire(blocking=self.datos is None):
            return self.datos
        try:
            if self.datos is not None and time.time() - self.ts < DATOS_TTL:
                return self.datos
            self._refrescar()
            return self.datos
        finally:
            self.lock.release()

    def _reintentar_pronto(self):
        self.ts = time.time() - DATOS_TTL + DATOS_REINTENTO

    def _refrescar(self):
        if DATOS_DESDE_GITHUB:
            try:
                res = _descargar_json(self.archivo, self.etag_visto if self.datos is not None else None)
                if res is _SIN_CAMBIOS:
                    self.ts = time.time(); self.error = None
                    return
                datos, etag = res
                self.etag_visto = etag
                if self.valido(datos):
                    self.datos, self.origen = datos, "github"
                    self.ts = time.time(); self.ultima_descarga = self.ts; self.error = None
                    return
                self.error = f"{self.archivo} en GitHub no es válido (vacío o incompleto)"
            except Exception as e:
                self.error = f"{type(e).__name__}: {str(e)[:150]}"
            print(f"⚠️ {self.error}")
            if self.datos is not None and self.valido(self.datos):
                self._reintentar_pronto()                      # se conserva la última copia buena
                return
            try:                                               # backup remoto (copia nocturna de GitHub)
                res = _descargar_json(self.backup)
                if res is not _SIN_CAMBIOS and self.valido(res[0]):
                    self.datos, self.origen = res[0], "github-backup"
                    self._reintentar_pronto()
                    return
            except Exception as e:
                print(f"⚠️ Tampoco se pudo leer {self.backup} de GitHub: {type(e).__name__}")
        # Respaldo local (los archivos que se desplegaron con la app)
        datos = _leer_json_local(self.archivo)
        if self.valido(datos):
            self.datos, self.origen = datos, "local"
        else:
            print(f"⚠️ Usando backup local para {self.archivo}")
            backup = _leer_json_local(self.backup)
            if backup is not None:
                self.datos, self.origen = backup, "local-backup"
            else:
                self.datos, self.origen = (datos if datos is not None else self.vacio), "ninguno"
        if DATOS_DESDE_GITHUB: self._reintentar_pronto()
        else: self.ts = time.time()

    def estado(self):
        fmt = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None
        return {"origen": self.origen, "etag": self.etag_visto, "ultima_descarga_ok": fmt(self.ultima_descarga),
                "ultima_comprobacion": fmt(self.ts) if self.datos is not None else None, "error": self.error,
                "tiene_datos": self.datos is not None and self.valido(self.datos)}

_FUENTE_LIGA = _FuenteDatos("datos_liga.json", "datos_liga_backup.json",
                            lambda d: isinstance(d, dict) and bool(d.get("competiciones")) and isinstance(d.get("resultados"), dict), None)
_FUENTE_CANAL = _FuenteDatos("datos_canal.json", "datos_canal_backup.json",
                             lambda d: isinstance(d, dict) and len(d.get("partidos", [])) > 0,
                             {"equipos": {}, "partidos": [], "clasificacion": {}})

# Fútbol 7 de la RFFM (deporte "5"): mismo formato que ECM. El catálogo (competiciones, grupos, equipos) es un archivo aparte.
_FUENTE_RFFM = _FuenteDatos("datos_rffm.json", "datos_rffm_backup.json",
                            lambda d: isinstance(d, dict) and "resultados" in d,
                            {"calendario": {}, "resultados": {}, "clasificacion": {}})
_FUENTE_RFFM_CAT = _FuenteDatos("datos_rffm_catalogo.json", "datos_rffm_catalogo_backup.json",
                                lambda d: isinstance(d, dict) and bool(d.get("competiciones")),
                                {"competiciones": [], "equipos": {}})

# Fútbol Asturias (deporte "6", solo administrador): mismo formato que ECM, con catálogo, equipos y goleadores dentro del mismo archivo.
_FUENTE_AST = _FuenteDatos("datos_asturias.json", "datos_asturias_backup.json",
                           lambda d: isinstance(d, dict) and "resultados" in d,
                           {"competiciones": [], "equipos": {}, "calendario": {}, "resultados": {}, "clasificacion": {}, "goleadores": {}})
_ADMIN_PIN = os.environ.get("ADMIN_PIN", "11235813")

def _pin_valido(pin):
    # Se compara en bytes: compare_digest da error con texto no ASCII
    return hmac.compare_digest(str(pin).encode("utf-8"), _ADMIN_PIN.encode("utf-8"))

def _exigir_admin(request):
    """Fútbol Asturias solo se sirve a quien manda la cabecera X-Admin-Pin (la app la añade en modo administrador)."""
    if not _pin_valido(request.headers.get("x-admin-pin", "")):
        raise HTTPException(status_code=403, detail="Solo administrador")

_PALABRAS_SIN_INICIAL = {"cf", "cd", "ud", "sd", "fc", "ad", "sad", "club", "de", "del", "la", "las", "los", "el", "y", "c", "b", "a", "rc", "sc", "ac", "sdr", "ccd", "cp", "u", "d"}

def _iniciales_equipo(nombre):
    """'Caudal Deportivo' -> 'CD'; 'Real Sporting B' -> 'RS'; 'CD Lealtad de Villaviciosa' -> 'LV'."""
    palabras = [w for w in re.split(r"[^0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", nombre or "") if w]
    utiles = [w for w in palabras if w.lower() not in _PALABRAS_SIN_INICIAL] or palabras
    if len(utiles) == 1 and len(utiles[0]) >= 2: return utiles[0][:2].upper()   # una sola palabra útil: sus dos primeras letras ('Ayer' -> 'AY')
    return "".join(w[0] for w in utiles[:2]).upper() or "?"

def _ast_ini(obj):
    """Fútbol Asturias: los equipos sin escudo reciben una insignia con sus iniciales (/ast-ini/XX.svg) en lugar del logo genérico."""
    if isinstance(obj, list): return [_ast_ini(x) for x in obj]
    if isinstance(obj, dict):
        res = {}
        for k, v in obj.items():
            if k == "URLEscudoEquipoLocal" and not v and obj.get("EquipoLocal"): v = "/ast-ini/" + urllib.parse.quote(_iniciales_equipo(obj["EquipoLocal"])) + ".svg"
            elif k == "URLEscudoEquipoVisitante" and not v and obj.get("EquipoVisitante"): v = "/ast-ini/" + urllib.parse.quote(_iniciales_equipo(obj["EquipoVisitante"])) + ".svg"
            elif k == "URLEscudo" and not v and obj.get("NombreEquipo"): v = "/ast-ini/" + urllib.parse.quote(_iniciales_equipo(obj["NombreEquipo"])) + ".svg"
            elif k == "e" and not v and obj.get("n"): v = "/ast-ini/" + urllib.parse.quote(_iniciales_equipo(obj["n"])) + ".svg"
            else: v = _ast_ini(v)
            res[k] = v
        return res
    return obj

@app.get("/ast-ini/{ini}.svg")
def get_ast_iniciales(ini: str):
    t = html.escape(ini[:3].upper())
    if not re.fullmatch(r"[0-9A-ZÁÉÍÓÚÜÑ?]{1,3}", t): raise HTTPException(status_code=404, detail="No existe")
    tam = 44 if len(t) == 1 else 38 if len(t) == 2 else 30
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96"><circle cx="48" cy="48" r="45" fill="#FBEFD5" stroke="#B7791F" stroke-width="4"/>'
           f'<text x="48" y="48" text-anchor="middle" dominant-baseline="central" font-family="Arial,Helvetica,sans-serif" font-weight="800" font-size="{tam}" fill="#8A5A12">{t}</text></svg>')
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=2592000"})

def cargar_datos_ast():
    return _FUENTE_AST.obtener()

def cargar_datos():
    return _FUENTE_LIGA.obtener()

def cargar_datos_rffm():
    return _FUENTE_RFFM.obtener()

def cargar_catalogo_rffm():
    return _FUENTE_RFFM_CAT.obtener()

def _datos_deporte(id_deporte):
    d = str(id_deporte)
    return cargar_datos_rffm() if d == "5" else cargar_datos_ast() if d == "6" else cargar_datos()

def cargar_datos_canal():
    return _FUENTE_CANAL.obtener()

@app.get("/api/datos-estado")
def get_datos_estado():
    """De dónde salen ahora los datos (github / local / backup) y cuándo se comprobó por última vez."""
    return {"desde_github": DATOS_DESDE_GITHUB, "ttl_segundos": DATOS_TTL,
            "liga": _FUENTE_LIGA.estado(), "canal": _FUENTE_CANAL.estado(),
            "rffm": _FUENTE_RFFM.estado(), "rffm_catalogo": _FUENTE_RFFM_CAT.estado(), "asturias": _FUENTE_AST.estado(), "canal_temporada": _FUENTE_CANAL_TEMP.estado()}

# Temporada de la liga interna de Canal: años, mes de corte y fechas de cada jornada. Vive en datos_canal_temporada.json
# (se lee de GitHub como el resto de datos): al empezar una temporada nueva solo hay que editar ese archivo, sin tocar el código.
_CANAL_TEMPORADA_DEF = {"anio_inicio": 2026, "anio_fin": 2027, "mes_corte": 7, "jornadas": {
    "2026-09-26": 1, "2026-10-03": 1, "2026-10-10": 2, "2026-10-17": 2, "2026-10-21": 3, "2026-10-22": 3, "2026-10-23": 3,
    "2026-10-24": 4, "2026-10-31": 4, "2026-11-07": 5, "2026-11-14": 5, "2026-11-21": 6, "2026-11-28": 6,
    "2026-12-12": 7, "2026-12-19": 7, "2027-01-09": 8, "2027-01-16": 8, "2027-01-23": 9, "2027-01-30": 9,
    "2027-02-06": 10, "2027-02-13": 10, "2027-02-20": 11}}

def _canal_temporada_valida(d):
    return (isinstance(d, dict) and isinstance(d.get("jornadas"), dict) and bool(d["jornadas"])
            and all(isinstance(d.get(k), int) for k in ("anio_inicio", "anio_fin", "mes_corte")))

_FUENTE_CANAL_TEMP = _FuenteDatos("datos_canal_temporada.json", "datos_canal_temporada_backup.json",
                                  _canal_temporada_valida, _CANAL_TEMPORADA_DEF)

def _temporada_canal():
    d = _FUENTE_CANAL_TEMP.obtener()
    return d if _canal_temporada_valida(d) else _CANAL_TEMPORADA_DEF

_ARRANQUE = time.time()
_REPO_KB = {"valor": None, "ts": 0.0}

def _tamano_repo_kb():
    """Tamaño del repositorio en GitHub (KB), consultado como mucho cada 6 horas. None si no se puede leer."""
    if time.time() - _REPO_KB["ts"] < 6 * 3600:
        return _REPO_KB["valor"]
    _REPO_KB["ts"] = time.time()
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{GITHUB_REPO}", headers={"User-Agent": "LigaFutbol-App", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=8) as r:
            _REPO_KB["valor"] = int(json.loads(r.read().decode("utf-8")).get("size"))
    except Exception:
        pass
    return _REPO_KB["valor"]

@app.get("/api/salud")
def get_salud(request: Request):
    """Estado de la app para el administrador: fuentes de datos, memoria, avisos pendientes y alertas."""
    _exigir_admin(request)
    for f in (cargar_datos, cargar_datos_canal, cargar_datos_rffm, cargar_catalogo_rffm, cargar_datos_ast): f()
    _FUENTE_CANAL_TEMP.obtener()
    fuentes = {"liga": _FUENTE_LIGA, "canal": _FUENTE_CANAL, "rffm": _FUENTE_RFFM, "rffm_catalogo": _FUENTE_RFFM_CAT,
               "asturias": _FUENTE_AST, "canal_temporada": _FUENTE_CANAL_TEMP}
    alertas = []
    estado = {}
    for nombre, fu in fuentes.items():
        e = fu.estado()
        if fu.ultima_descarga: e["edad_ultima_descarga_h"] = round((time.time() - fu.ultima_descarga) / 3600, 1)
        estado[nombre] = e
        if not e["tiene_datos"]: alertas.append(f"{nombre}: sin datos válidos")
        elif DATOS_DESDE_GITHUB and e["origen"] != "github": alertas.append(f"{nombre}: usando {e['origen']} (no GitHub)")
        if e["error"]: alertas.append(f"{nombre}: {e['error']}")
    try:
        import resource
        mem_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    except Exception:
        mem_mb = None
    if mem_mb and mem_mb > 400: alertas.append(f"memoria alta: {mem_mb} MB de 512")
    repo_kb = _tamano_repo_kb()
    if repo_kb and repo_kb > 700 * 1024: alertas.append(f"repositorio grande: {round(repo_kb / 1024)} MB (aviso a partir de 700 MB)")
    t = _temporada_canal()
    return {"alertas": alertas, "fuentes": estado, "memoria_pico_mb": mem_mb, "avisos_pendientes": len(SOLICITUDES_PENDIENTES),
            "uptime_h": round((time.time() - _ARRANQUE) / 3600, 1), "repo_mb": round(repo_kb / 1024, 1) if repo_kb else None,
            "canal_temporada": f"{t['anio_inicio']}-{t['anio_fin']}"}

def corregir_anio(fecha_str, t=None):
    if not fecha_str or len(fecha_str) < 7: return fecha_str
    t = t or _temporada_canal()
    try:
        mes = int(fecha_str[5:7])
        anio = t["anio_fin"] if mes <= t["mes_corte"] else t["anio_inicio"]
        return str(anio) + fecha_str[4:]
    except Exception: return fecha_str

def _jornada_canal_por_fecha(fecha, mapa):
    """Jornada de una fecha según la tabla de la temporada. Si la fecha no está en la tabla se usa la de la
    fecha anterior más cercana (o la 1ª si es anterior a todas), para que ningún partido desaparezca."""
    if fecha in mapa: return mapa[fecha]
    previas = [f for f in mapa if f <= fecha]
    return mapa[max(previas)] if previas else mapa[min(mapa)]

def calcular_jornadas_canal(partidos, categoria):
    """Reparte los partidos de Canal en jornadas por fecha. Cada partido sale UNA sola vez: si un equipo ya juega
    en esa jornada, el partido pasa a la jornada 12 («Partidos adicionales») y no se repite en su jornada de origen."""
    temporada = _temporada_canal()
    mapa_fechas = temporada["jornadas"]
    ultima = max(mapa_fechas.values())
    extra = ultima + 1

    for p in partidos:
        p["FechaHora"] = corregir_anio(p.get("FechaHora", ""), temporada)
        p["Fecha"] = p["FechaHora"].split("T")[0]
        p["JornadaBase"] = _jornada_canal_por_fecha(p["Fecha"], mapa_fechas)
        p["Descolgado"] = False
        p["NumeroJornada"] = p["JornadaBase"]
        # El extractor de Canal marca Cambio=True en todo partido que aparece en el PDF
        # de horarios, no solo en los que cambian. Se ignora: la app detecta los cambios
        # reales comparando fecha y campo con lo que vio la última vez (snapshot).
        p["Cambio"] = False

    partidos.sort(key=lambda x: (x["JornadaBase"], x["FechaHora"]))
    jornadas_finales = {j: [] for j in range(1, ultima + 1)}
    adicionales = []

    for j in range(1, ultima + 1):
        equipos_jugando = set()
        for p in sorted((q for q in partidos if q["JornadaBase"] == j), key=lambda x: x["FechaHora"]):
            loc, vis = p["EquipoLocal"], p["EquipoVisitante"]
            if loc not in equipos_jugando and vis not in equipos_jugando:
                equipos_jugando.update((loc, vis))
                jornadas_finales[j].append(p)
            else:
                p["Descolgado"] = True
                p["NumeroJornada"] = extra
                adicionales.append(p)

    if adicionales:
        jornadas_finales[extra] = sorted(adicionales, key=lambda x: x["FechaHora"])

    partidos_finales = []
    for j in sorted(jornadas_finales.keys()):
        partidos_finales.extend(jornadas_finales[j])
    return partidos_finales, jornadas_finales

@app.get("/api/competiciones/{id_deporte}")
def get_competiciones(id_deporte: str, request: Request):
    if id_deporte == "4": return []
    if id_deporte == "6":
        _exigir_admin(request)
        return [{"Id": c["Id"], "IdCategoria": c.get("IdCategoria", 0), "Nombre": c["Nombre"]} for c in (cargar_datos_ast() or {}).get("competiciones", [])]
    if id_deporte == "5":
        return [{"Id": c["Id"], "IdCategoria": c.get("IdCategoria", 0), "Nombre": c["Nombre"]} for c in (cargar_catalogo_rffm() or {}).get("competiciones", [])]
    datos = cargar_datos()
    if not datos: return []
    return datos["competiciones"].get(str(id_deporte), [])

@app.get("/api/grupos/{id_categoria}/{id_competicion}")
def get_grupos(id_categoria: str, id_competicion: str, request: Request):
    if id_categoria == "99": return []
    for comp in (cargar_datos_ast() or {}).get("competiciones", []):
        if str(comp["Id"]) == id_competicion:
            _exigir_admin(request)
            return [{"Id": g["Id"], "Nombre": g["Nombre"]} for g in comp.get("Grupos", [])]
    for comp in (cargar_catalogo_rffm() or {}).get("competiciones", []):
        if str(comp["Id"]) == id_competicion:
            return [{"Id": g["Id"], "Nombre": g["Nombre"]} for g in comp.get("Grupos", [])]
    datos = cargar_datos()
    if not datos: return []
    for id_dep, lista_comps in datos["competiciones"].items():
        for comp in lista_comps:
            if str(comp["Id"]) == id_competicion:
                return comp.get("Grupos", [])
    return []

# Escudos de la RFFM: la web de la RFFM no deja enlazarlos desde otras webs, así que el extractor los guarda reducidos (96 px) en
# static/escudos/rffm/<hash>.png. Aquí se reescribe la URL original a /rffm-escudo/<hash>.png al servir los datos.
_RFFM_ESC_BASE = "https://www.rffm.es/pnfg/pimg/"
_RFFM_ESC_DIR = os.path.join(tempfile.gettempdir(), "rffm_escudos")
_RE_ESC_RFFM = re.compile(r"[0-9a-f]{16}\.png")

def _esc_rffm(url):
    if not isinstance(url, str) or not url.startswith("https://www.rffm.es"): return url
    if not url.startswith(_RFFM_ESC_BASE): return ""
    return "/rffm-escudo/" + hashlib.sha1(url.split("?")[0].encode("utf-8")).hexdigest()[:16] + ".png"

_RE_COD_CAMPO = re.compile(r"\s*\((?:[A-Z]{1,3})\)")

# Campos cuyo nombre solo no basta para Google Maps (dirección oficial: Comunidad de Madrid, centros educativos).
_DIRECCIONES_CAMPO_RFFM = {
    "COLEGIO NUESTRA SEÑORA DEL RECUERDO": "Colegio Nuestra Señora del Recuerdo, Plaza del Duque de Pastrana 5, 28036",
    # Direcciones oficiales (Comunidad de Madrid / BOCM): sin ellas Google busca el nombre suelto y cae en otro sitio.
    "COLEGIO NUESTRA SEÑORA DEL BUEN CONSEJO": "Colegio Nuestra Señora del Buen Consejo, Calle Ábalos 5, 28043",
    "COLEGIO VALDELUZ": "Colegio Valdeluz, Calle de Fermín Caballero 53, 28034",
    # Nombre oficial de la instalación (dato facilitado por el usuario; no hay calle publicada): Instalación Deportiva Municipal de El Pardo.
    "EL PARDO, MINGORRUBIO": "IDM Campo de fútbol Mingorrubio, El Pardo",
}

def _campo_rffm(nombre):
    """La RFFM solo da el nombre del campo ('EL PARDO - MINGORRUBIO (HA)(HA)'): se limpia y se acota a Madrid para que el mapa no lo busque en otro país."""
    n = _RE_COD_CAMPO.sub("", nombre or "")
    n = re.sub(r"\bNTRA\.?", "NUESTRA", n, flags=re.I)
    n = re.sub(r"\bSRA\.?", "SEÑORA", n, flags=re.I)
    n = re.sub(r"\bCOL\.(?=\s)", "COLEGIO", n, flags=re.I)
    n = re.sub(r"\s+", " ", n.replace(" - ", ", ")).strip(" ,")
    return _DIRECCIONES_CAMPO_RFFM.get(n.upper(), n)

def _reescribir_escudos(obj):
    if isinstance(obj, list): return [_reescribir_escudos(x) for x in obj]
    if isinstance(obj, dict):
        if isinstance(obj.get("CampoJuego"), dict) and "Campo" in obj and "IdEquipoLocal" in obj:
            obj = dict(obj)
            c = _campo_rffm(obj.get("Campo"))
            obj["Campo"] = c
            obj["CampoJuego"] = {"Nombre": c, "Direccion": c, "CP": "", "Municipio": "Madrid, España" if c else ""}
        return {k: (_esc_rffm(v) if k.startswith("URLEscudo") or k == "e" else _reescribir_escudos(v)) for k, v in obj.items()}
    return obj

def _servir_escudo(carpeta, nombre):
    """Sirve un escudo: 1) el desplegado con la app, 2) caché en disco temporal, 3) GitHub (los escudos nuevos llegan sin nuevo despliegue)."""
    if not _RE_ESC_RFFM.fullmatch(nombre):
        raise HTTPException(status_code=404, detail="No existe")
    cab = {"Cache-Control": "public, max-age=2592000"}
    tmp = _RFFM_ESC_DIR if carpeta == "rffm" else _RFFM_ESC_DIR + "_" + carpeta
    try: os.makedirs(tmp, exist_ok=True)
    except OSError: pass
    for ruta in (os.path.join("static", "escudos", carpeta, nombre), os.path.join(tmp, nombre)):
        try:
            if os.path.exists(ruta):
                with open(ruta, "rb") as f: return Response(content=f.read(), media_type="image/png", headers=cab)
        except OSError: pass
    try:
        req = urllib.request.Request(RAW_BASE + f"static/escudos/{carpeta}/" + nombre, headers={"User-Agent": "LigaFutbol-App"})
        with urllib.request.urlopen(req, timeout=10) as r:
            datos = r.read(300 * 1024 + 1)
        if not datos.startswith(b"\x89PNG") or len(datos) > 300 * 1024: raise ValueError("no es un PNG válido")
    except Exception as e:
        raise HTTPException(status_code=404, detail="No disponible")
    try:
        with open(os.path.join(tmp, nombre), "wb") as f: f.write(datos)   # caché en disco: si falla, se sirve igualmente
    except OSError: pass
    return Response(content=datos, media_type="image/png", headers=cab)

@app.get("/rffm-escudo/{nombre}")
def get_escudo_rffm(nombre: str):
    return _servir_escudo("rffm", nombre)

@app.get("/ast-escudo/{nombre}")
def get_escudo_ast(nombre: str):
    return _servir_escudo("ast", nombre)

@app.get("/api/equipos_rffm/{id_grupo}")
def get_equipos_rffm(id_grupo: str):
    """Equipos de un grupo de la RFFM: [{n: nombre, e: escudo}]"""
    return _reescribir_escudos(((cargar_catalogo_rffm() or {}).get("equipos") or {}).get(str(id_grupo), []))

_RFFM_SEGUIDOS = "datos_rffm_seguidos.json"

class SeguirRFFM(BaseModel):
    competicion: str
    grupo: str

@app.post("/api/seguir-rffm")
def post_seguir_rffm(req: SeguirRFFM):
    """Apunta el grupo para que el extractor lo descargue. Solo acepta grupos que existen en el catálogo."""
    comp, grupo = req.competicion.strip(), req.grupo.strip()
    if not (comp.isdigit() and grupo.isdigit()):
        raise HTTPException(status_code=400, detail="Datos no válidos")
    cat = cargar_catalogo_rffm() or {}
    if not any(str(c["Id"]) == comp and any(str(g["Id"]) == grupo for g in c.get("Grupos", [])) for c in cat.get("competiciones", [])):
        raise HTTPException(status_code=404, detail="Grupo desconocido")
    clave = f"5_{comp}_0_{grupo}"
    if clave in ((cargar_datos_rffm() or {}).get("resultados") or {}):
        return {"status": "ok", "nuevo": False}
    with github_lock:
        res = _github_api("GET", _RFFM_SEGUIDOS)
        lista, sha = [], None
        if res and "content" in res:
            lista, sha = json.loads(base64.b64decode(res["content"]).decode("utf-8")), res["sha"]
        if any(str(x.get("c")) == comp and str(x.get("g")) == grupo for x in lista):
            nuevo = False
        else:
            lista.append({"c": comp, "g": grupo})
            data = {"message": "Seguir grupo RFFM", "branch": GITHUB_BRANCH,
                    "content": base64.b64encode(json.dumps(lista, ensure_ascii=False, indent=1).encode("utf-8")).decode("utf-8")}
            if sha: data["sha"] = sha
            _github_api("PUT", _RFFM_SEGUIDOS, data)
            nuevo = True
    return {"status": "ok", "nuevo": nuevo}

@app.get("/api/equipos_ast/{id_grupo}")
def get_equipos_ast(id_grupo: str, request: Request):
    """Equipos de un grupo de Fútbol Asturias: [{n: nombre, e: escudo}] (solo administrador)."""
    _exigir_admin(request)
    return _ast_ini(((cargar_datos_ast() or {}).get("equipos") or {}).get(str(id_grupo), []))

@app.get("/api/goleadores/{id_deporte}/{id_competicion}/{id_categoria}/{id_grupo}")
def get_goleadores(id_deporte: str, id_competicion: str, id_categoria: str, id_grupo: str, request: Request):
    """Máximos goleadores del grupo (hoy solo Fútbol Asturias)."""
    if id_deporte != "6": return []
    _exigir_admin(request)
    return ((cargar_datos_ast() or {}).get("goleadores") or {}).get(f"{id_deporte}_{id_competicion}_{id_categoria}_{id_grupo}", [])

@app.get("/api/equipos_canal")
def get_equipos_canal():
    datos_canal = cargar_datos_canal()
    return datos_canal.get("equipos", {})

@app.get("/api/calendario/{id_deporte}/{id_competicion}/{id_categoria}/{id_grupo}/{id_jornada}")
def get_calendario(id_deporte: str, id_competicion: str, id_categoria: str, id_grupo: str, id_jornada: str, request: Request):
    if id_deporte == "6": _exigir_admin(request)
    if id_deporte == "4":
        datos_canal = cargar_datos_canal()
        partidos = [p for p in datos_canal.get("partidos", []) if p.get("EquipoLocal", "").startswith(id_categoria) or p.get("EquipoVisitante", "").startswith(id_categoria)]
        partidos_finales, jornadas_dict = calcular_jornadas_canal(partidos, id_categoria)
        jornadas_nums = sorted(list(jornadas_dict.keys()))
        lista_jornadas = [{"NumeroJornada": j, "Id": j} for j in jornadas_nums]
        return {
            "jornadas": lista_jornadas,
            "jornada": {
                "NumeroJornada": int(id_jornada) if id_jornada != "0" and jornadas_nums else (jornadas_nums[0] if jornadas_nums else 0),
                "Enfrentamientos": partidos_finales
            }
        }

    datos = _datos_deporte(id_deporte)
    if not datos: raise HTTPException(status_code=500, detail="No hay datos")
    key = f"{id_deporte}_{id_competicion}_{id_categoria}_{id_grupo}"
    calendario_guardado = (datos.get("calendario") or {}).get(key)
    if not calendario_guardado: return {"jornada": {"Enfrentamientos": []}, "jornadas": []}
    if id_deporte == "5": calendario_guardado = _reescribir_escudos(calendario_guardado)
    if id_deporte == "6": calendario_guardado = _ast_ini(calendario_guardado)
    if id_jornada == "0": return calendario_guardado
    jornadas = calendario_guardado.get("jornadas", [])
    for j in jornadas:
        if str(j.get("Id")) == id_jornada:
            enfrentamientos = [p for p in (datos.get("resultados") or {}).get(key, []) if str(p.get("NumeroJornada")) == str(j.get("NumeroJornada"))]
            if id_deporte == "5": enfrentamientos = _reescribir_escudos(enfrentamientos)
            if id_deporte == "6": enfrentamientos = _ast_ini(enfrentamientos)
            j_custom = j.copy()
            j_custom["Enfrentamientos"] = enfrentamientos
            return {"jornada": j_custom, "jornadas": jornadas}
    return calendario_guardado

@app.get("/api/resultados/{id_deporte}/{id_competicion}/{id_categoria}/{id_grupo}")
def get_resultados(id_deporte: str, id_competicion: str, id_categoria: str, id_grupo: str, request: Request):
    if id_deporte == "6": _exigir_admin(request)
    if id_deporte == "4":
        datos_canal = cargar_datos_canal()
        partidos = [p for p in datos_canal.get("partidos", []) if p.get("EquipoLocal", "").startswith(id_categoria) or p.get("EquipoVisitante", "").startswith(id_categoria)]
        partidos_finales, _ = calcular_jornadas_canal(partidos, id_categoria)
        partidos_finales.sort(key=lambda x: (x["NumeroJornada"], x["FechaHora"]))
        return partidos_finales

    datos = _datos_deporte(id_deporte)
    if not datos: return []
    key = f"{id_deporte}_{id_competicion}_{id_categoria}_{id_grupo}"
    res = (datos.get("resultados") or {}).get(key, [])
    return _reescribir_escudos(res) if id_deporte == "5" else _ast_ini(res) if id_deporte == "6" else res

@app.get("/api/clasificacion/{id_deporte}/{id_competicion}/{id_categoria}/{id_grupo}")
def get_clasificacion(id_deporte: str, id_competicion: str, id_categoria: str, id_grupo: str, request: Request):
    if id_deporte == "6": _exigir_admin(request)
    if id_deporte == "4":
        datos_canal = cargar_datos_canal()
        return datos_canal.get("clasificacion", {}).get(id_categoria, [])
    datos = _datos_deporte(id_deporte)
    if not datos: return []
    key = f"{id_deporte}_{id_competicion}_{id_categoria}_{id_grupo}"
    res = (datos.get("clasificacion") or {}).get(key, [])
    return _reescribir_escudos(res) if id_deporte == "5" else _ast_ini(res) if id_deporte == "6" else res

def _ics_escape(texto):
    """Escapa texto para iCalendar (RFC 5545). También evita que un valor con saltos de línea inyecte campos."""
    return (str(texto).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", ""))

def _ics_fold(linea):
    """Líneas de máximo 75 octetos; las continuaciones empiezan con un espacio."""
    partes = []
    while len(linea.encode("utf-8")) > 75:
        corte = 75
        while len(linea[:corte].encode("utf-8")) > 75:
            corte -= 1
        partes.append(linea[:corte])
        linea = " " + linea[corte:]
    partes.append(linea)
    return "\r\n".join(partes)

def _parse_alarmas(texto):
    """'1440,60' -> [1440, 60]. Ignora valores no válidos; máximo 5 avisos, entre 0 min y 30 días."""
    salida = []
    for trozo in (texto or "").split(","):
        trozo = trozo.strip()
        if trozo.isdigit() and 0 <= int(trozo) <= 43200 and int(trozo) not in salida:
            salida.append(int(trozo))
    return salida[:5]

def _texto_antes(minutos):
    if minutos == 0: return "Ahora"
    if minutos % 1440 == 0: d = minutos // 1440; return "En 1 día" if d == 1 else f"En {d} días"
    if minutos % 60 == 0: h = minutos // 60; return "En 1 hora" if h == 1 else f"En {h} horas"
    return f"En {minutos} min"

@app.get("/api/ics")
def get_ics(titulo: str, fecha: str, lugar: str, deporte: str = "2", alarmas: str = "1440,60", margen: int = 30):
    try:
        margen = max(0, min(int(margen), 180))
        fecha_dt = datetime.fromisoformat(fecha)
        if deporte == "4":
            hora_inicio_evento = fecha_dt
            hora_fin_evento = fecha_dt + timedelta(minutes=60)
            descripcion = "Partido de Liga Interna (Escuela Canal)."
        elif deporte in ("5", "6"):
            hora_inicio_evento = fecha_dt - timedelta(minutes=margen)
            hora_fin_evento = fecha_dt + timedelta(minutes=70)
            descripcion = f"Convocatoria {margen} min antes.\nEl partido comienza a las {fecha_dt.strftime('%H:%M')}h."
        else:
            hora_inicio_evento = fecha_dt - timedelta(minutes=margen)
            hora_fin_evento = hora_inicio_evento + timedelta(minutes=75 + margen)
            tipo_campo = "Exterior" if ("EXTERIOR" in lugar.upper() or "AIRE LIBRE" in lugar.upper()) else "Pabellón"
            descripcion = f"Convocatoria {margen} min antes.\nEl partido comienza a las {fecha_dt.strftime('%H:%M')}h.\nCampo: {tipo_campo}."
        dtstart = hora_inicio_evento.strftime("%Y%m%dT%H%M%S")
        dtend = hora_fin_evento.strftime("%Y%m%dT%H%M%S")
    except Exception:
        return Response(status_code=400, content="Fecha inválida")
    lista_alarmas = _parse_alarmas(alarmas) if alarmas.strip() != "" else []
    # UID estable: si se vuelve a descargar el mismo partido, el calendario lo actualiza en vez de duplicarlo
    uid = hashlib.md5(f"{titulo}|{fecha}|{lugar}|{deporte}".encode("utf-8")).hexdigest() + "@ligafutbol"
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lineas = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//LigaFutbol//ES", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{dtstamp}",
        f"SUMMARY:{_ics_escape(titulo)}",
        f"DTSTART:{dtstart}",
        f"DTEND:{dtend}",
        f"LOCATION:{_ics_escape(lugar)}",
        f"DESCRIPTION:{_ics_escape(descripcion)}",
    ]
    for m in lista_alarmas:
        lineas += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_ics_escape(_texto_antes(m) + ': ' + titulo)}", f"TRIGGER:-PT{m}M", "END:VALARM"]
    lineas += ["END:VEVENT", "END:VCALENDAR"]
    ics_content = "\r\n".join(_ics_fold(l) for l in lineas) + "\r\n"
    return Response(content=ics_content, media_type="text/calendar", headers={"Content-Disposition": "attachment; filename=partido.ics"})
