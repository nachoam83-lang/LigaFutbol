# Ligas Infantiles (LigaPSJ)

PWA para seguir ligas infantiles: agenda familiar, resultados, clasificaciones, previsión estadística, avisos push y calendario `.ics`.
Producción: https://ligapsj.onrender.com · Estado detallado, riesgos y procedimientos: [`docs/ESTADO_APP.md`](docs/ESTADO_APP.md)

## Arquitectura (resumen)
| Pieza | Dónde | Función |
|---|---|---|
| App (HTML+JS) | `static/index.html`, `static/sw.js`, `static/manifest.json` | Interfaz, estado en `localStorage`, Tailwind por CDN |
| API | `main.py` (FastAPI) en Render (plan gratis, autodeploy de `main`) | Sirve la app y los datos; lee los JSON de GitHub (raw) con copia local de respaldo |
| Extractores | `extractor*.py` + `.github/workflows/*.yml` | Descargan datos y los suben a `main` (ECM, Canal, RFFM, Asturias) |
| Control de calidad | `extractor_control.py` | Rechaza datos vacíos o con pérdidas >30 %, y gestiona los backups |
| Worker | `cloudflare/ecm-proxy.js` (Cloudflare) | Proxy con IP española para ECM, disparador por cron y registro de suscripciones push (KV `SUBS`) |
| Avisos push | `notificar_push.py` | Compara datos antes/después y envía avisos (VAPID) |

## Datos (todos en la raíz, se leen de GitHub sin redesplegar)
`datos_liga.json` (ECM) · `datos_canal.json` · `datos_canal_temporada.json` (años y jornadas de Canal) · `datos_rffm.json` · `datos_rffm_catalogo.json` · `datos_asturias*.json` (solo administrador) · `*_backup.json` (copias de seguridad).

## Reglas de trabajo
- Trabajar solo en `main`, con commits pequeños. Cada cambio en `static/index.html`, `main.py`, `requirements.txt`, `README.md`, `docs/` o `tests/` **cuesta 1 build en Render**; los datos, `extractor*.py`, `.github/**` y `cloudflare/**` no (Render > Settings > Build Filters).
- La versión visible está en `static/index.html` (cabecera y Ajustes); no se cambia sin pedirlo. La caché del service worker se renueva sola en cada despliegue.
- Antes de subir cambios de interfaz: `node tests/smoke.js` y `node tests/interfaz.js` (necesitan Playwright). Las pruebas del servidor (`pytest tests/`) se ejecutan solas en GitHub Actions.

## Cambio de temporada (cada verano)
1. Editar **`datos_canal_temporada.json`**: `temporada`, `anio_inicio`, `anio_fin` y las fechas de cada jornada. No hace falta tocar código.
2. ECM, RFFM y Asturias detectan la temporada solos. Si los datos nuevos son muy distintos de los antiguos, los workflows fallarán a propósito (aviso en *Issues*): lanzarlos a mano en *Actions → Run workflow* marcando **Forzar**.
3. Revisar `/api/salud` (con cabecera `X-Admin-Pin`) y que no haya *Issues* abiertos.

## Variables y secretos
- **Render**: `GITHUB_TOKEN` (escritura de `grupos.json` y seguidos), `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`; opcionales `ADMIN_PIN`, `DATOS_DESDE_GITHUB` (0 = solo archivos locales), `DATOS_TTL_SEGUNDOS`.
- **GitHub Actions (secrets)**: `ECM_WORKER`, `ECM_WORKER_KEY`, `VAPID_PRIVATE`, opcional `ECM_PROXY`; variable `RUNNER` (VM propia en Madrid, opcional).
- **Worker de Cloudflare**: `KEY`, `GH_TOKEN`, `GH_REPO`, binding KV `SUBS`. El Worker **se despliega a mano** (panel de Cloudflare o `wrangler`): cambiar `cloudflare/ecm-proxy.js` en GitHub no lo actualiza.

## Si algo falla
- *Issues* con título «⚠️ Falló: …»: un workflow ha fallado; el enlace lleva a la ejecución. Los datos anteriores se conservan.
- Datos raros en la app: Ajustes → «Limpiar Caché y Actualizar». Si persiste, `/api/datos-estado` (público) indica de dónde salen los datos.
- Servidor: `/api/salud` (administrador) lista alertas de fuentes, memoria y tamaño del repositorio.
