# Auditoría 1 (inicial) — Ligas Infantiles (LigaPSJ) — 16/12/2026

> **Documento histórico.** Todos los hallazgos de Alta y Media se resolvieron el mismo día; el estado actual está en `ESTADO_APP.md`.

Versión auditada: v1.07.00, commit `eee2cea` (main).
Etiquetas: **[H]** hecho verificado (código leído o prueba ejecutada) · **[Hip]** hipótesis no probada en producción.

## Alcance y límites
- Revisado: `main.py` (completo), `sw.js`, `cloudflare/ecm-proxy.js`, 7 workflows, `notificar_push.py`, extractores (grep dirigido), `static/index.html` (sintaxis JS, grep de patrones de riesgo y revisión de las zonas críticas; **no** línea a línea sus 4.578 líneas).
- Pruebas ejecutadas: `smoke.js` y `ast.js` (OK), `py_compile` (OK), `node --check` (OK), llamada directa a funciones de `main.py` con FastAPI simulado, histórico de ejecuciones de GitHub Actions, logs y memoria de Render.
- No se pudo: probar en navegador real con Tailwind (CDN bloqueado en el entorno), arrancar FastAPI real, comprobar el scroll del menú «Mis Equipos» en móvil.
- Fuera de alcance por decisiones previas tuyas: PIN/ADMIN_KEY en código, CORS `*`, Tailwind CDN, repo público.

## Resultado funcional (lo que va bien)
| Área | Resultado |
|---|---|
| Sintaxis Python / JS | OK [H] |
| Test de humo + test Asturias | OK, sin errores JS [H] |
| Workflows (últimas ejecuciones) | 0 fallos en ECM, RFFM, Asturias, recordatorio, prueba_app [H] |
| Memoria Render | 63–130 MB de 512 MB [H]; carga local de todos los datos: 87 MB [H] |
| Errores 5xx (7 días) | ≈30 el 15/12 en `/rffm-escudo/…` (en los logs de aplicación; el filtro de «petición» no los mostraba). Ninguno desde entonces [H] |
| «Exception in ASGI application» | 15/12 09:22–10:10 (≈30 trazas). Ninguna desde entonces. Causa no identificada (no se pudo leer la línea final del traceback) |
| `/api/ics` | Correcto; fecha/margen inválidos → 400 [H] |
| Escudos | Ruta con `../` → 404; solo acepta `[0-9a-f]{16}.png` [H] |
| Worker Cloudflare | Bien: CORS por origen, límites de tamaño, rutas admin con clave, dispatch limitado a 1/5 min |

## Hallazgos

### ALTA
**A1. Endpoints de administración sin autenticación** [H] — `main.py` 30, 91, 126.
`/api/admin/pendientes`, `/api/admin/resolver/{id}` y `/api/admin/limpiar` no comprueban nada. Cualquiera puede listar solicitudes, vaciarlas o **aprobar un borrado**, que elimina el grupo de WhatsApp de `grupos.json` en GitHub. Solo se exige PIN en Fútbol Asturias.
Arreglo: `_exigir_admin(request)` en los tres (la app ya envía `X-Admin-Pin`).

**A2. XSS almacenado en el banner del administrador** [H por lectura; no ejecutado en navegador] — `index.html` (script, ~l.164-176).
`/api/solicitar-borrado` es público y `equipo`/`motivo` se pintan con `innerHTML` sin `escHtml()`. Un atacante envía `<img src=x onerror=…>`; al abrir la app el administrador, se ejecuta y puede leer `admin_pin` de `localStorage`.
Arreglo: `escHtml(equipo)`, `escHtml(motivo)` y `Number(aviso.id)`; validar longitud/tipo en el servidor.

**A3. `/api/setup-webhook` público y basado en la cabecera Host** [Hip] — `main.py` 306-319.
Una petición con `Host: dominio-atacante` registra ese dominio como webhook de Telegram y entrega el `secret_token` (derivado del token del bot). Rompe las aprobaciones por Telegram y permite falsificar llamadas al webhook real.
Arreglo: URL fija (`https://ligapsj.onrender.com/...`) y exigir PIN.

### MEDIA
**M1. IDs de avisos duplicados** [H, reproducido] — `main.py` 47. `id = len(lista)+1`. Tras resolver el 1.º y añadir otro, los IDs quedan `[2, 3, 3]`; `resolver` actúa sobre el primero y elimina ambos. Arreglo: contador incremental.
**M2. `solicitar-borrado` sin validación ni límite** [H] — acepta 200 KB por campo y crece en memoria sin tope; con `equipo` no-texto y Telegram activo da 500. Arreglo: modelo Pydantic (`SolicitudBorrado` ya existe sin usar), máx. 200 caracteres y máx. ~50 pendientes.
**M3. Llamadas a Telegram sin timeout** [H] — `main.py` 81, 225, 232, 316. Un corte de red deja el hilo colgado. Arreglo: `timeout=10`.
**M4. Temporada del Canal fija en el código** [H] — `main.py` `corregir_anio`/`mapa_fechas` (fechas 2026-27), `extractor_canal.py` 36-38 y 177. En agosto de 2027 dejará de calcular jornadas. Hay que actualizarlo cada temporada.
**M5. Accesibilidad: zoom bloqueado** [H] — `maximum-scale=1.0, user-scalable=no`. Incumple WCAG 1.4.4; se corrige quitando ambos.
**M6. Peso del repositorio** [H] — `datos_liga.json` 19,3 MB (+ backup 19,3 MB) con 310 commits propios; `.git` ≈166 MB en el clon. Cada actualización añade ~19 MB al historial. No afecta hoy, pero encarece clones y construcciones. Opción futura: publicar los datos en una rama aparte o comprimirlos.
**M7. Backups remotos inexistentes** [H] — `main.py` busca `datos_rffm_backup.json`, `datos_rffm_catalogo_backup.json` y `datos_asturias_backup.json`; no existen. Para esas fuentes solo queda la «última copia buena en memoria» y el archivo local. Para ECM y Canal sí hay backup.
**M8. Workflows** [H] — `extractor.yml` usa `git add .` (puede subir archivos accidentales); `git pull --rebase … || true` oculta conflictos; `actions/checkout@v3` está obsoleto.

### BAJA
- 25 `catch {}` vacíos en el frontend y 5 `except:` desnudos en `main.py` (más 1 en `extractor_canal.py`): ocultan errores.
- `requirements.txt` sin versiones (`fastapi`, `uvicorn`, `requests`); Render usa Python 3.14. Un cambio en una dependencia puede romper el despliegue sin tocar el código.
- `verify=False` en extractores ECM y Canal (riesgo MITM bajo, datos públicos).
- `get_calendario` accede a `datos["calendario"]` sin `.get` y la validación de la fuente liga solo exige `competiciones` [Hip: KeyError si falta].
- Worker: `/push/sub` acepta cualquier endpoint `https` → el runner enviaría peticiones a esa URL (SSRF ciego, impacto bajo).
- `sw.js`: la versión de caché se cambia a mano y cachea respuestas `/api/` (incluidas las de Asturias) en el dispositivo.
- Manifest sin icono `maskable`.
- Archivos muertos: `escudo_canal (2).png`, `logo (old).png`, `datos_rffm_muestra.json`, `extractor_rffm_prueba.py`, `test_jornadas.py`, 4 workflows `probar_*.yml`.
- Nombres de equipo/competición en `<option>` y tarjetas insertados con `innerHTML` sin escapar (datos de federaciones y datos propios: riesgo bajo).

## Orden recomendado
1. **Un solo cambio en `main.py` + `index.html`** (1 build en Render): A1, A2, A3, M1, M2, M3, M5.
2. M7 (generar backups de RFFM/Asturias en los workflows) y fijar versiones de `requirements.txt`.
3. Limpieza de archivos muertos y `catch` vacíos (sin riesgo funcional).
4. M4: recordatorio antes de agosto de 2027.

Nota sobre el PIN: con el repositorio público, el PIN por defecto es visible, así que el acceso a Fútbol Asturias es de cortesía, no de seguridad. Lo dejaste como está; A1-A3 son independientes de esa decisión.
