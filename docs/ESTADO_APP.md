# Estado de la app y guía de mantenimiento — Ligas Infantiles (LigaPSJ)

Fecha: 16/12/2026 · Versión de la app: v1.08.00 · Rama: `main` · Producción: https://ligapsj.onrender.com
Etiquetas: **[H]** hecho verificado · **[Hip]** hipótesis o sin comprobar en producción · **[Est]** estimación.

## 1. Resumen ejecutivo
- La app funciona y los datos se actualizan solos (ECM, Canal, RFFM 7, Fútbol Asturias solo administrador). [H] 0 fallos en las últimas ejecuciones de todos los workflows; el único bloque de errores 5xx de la semana fue el 15/12 (≈30, todos en `/rffm-escudo/…`, ya corregido) y no hay ninguno desde las 10:10 de ese día.
- En esta jornada se resolvieron los 3 hallazgos de seguridad altos, los 8 medios y gran parte de los bajos (informe inicial en `AUDITORIA_1_inicial_2026-12-16.md`).
- Quedan riesgos conocidos y aceptados (sección 6) y 3 acciones tuyas pendientes (las pruebas automáticas están en verde) (sección 7).

## 2. Inventario
| Componente | Archivos | Notas |
|---|---|---|
| Interfaz | `static/index.html` (~4.600 líneas), `sw.js`, `manifest.json` | Tailwind por CDN (decisión: no quitarlo). La caché del service worker se versiona sola con un hash. |
| API | `main.py` | 27 rutas; FastAPI 0.168.1, uvicorn 0.58.0, requests 2.34.2 (fijadas). Python 3.14 en Render. |
| Extractores | `extractor.py` (ECM+Canal), `extractor_ecm.py`, `extractor_canal.py`, `extractor_rffm.py`, `extractor_asturias.py` | Descargan y suben a `main`. |
| Calidad de datos | `extractor_control.py` | `verificar` (rechaza vacío o <70 % de grupos/partidos) y `backup`. |
| Avisos | `notificar_push.py`, `cloudflare/ecm-proxy.js` | VAPID; suscripciones en KV. |
| Pruebas | `tests/smoke.js`, `tests/interfaz.js`, `tests/test_backend.py`, `tests/test_control.py` | Se ejecutan en GitHub Actions (`prueba_app.yml`, `prueba_backend.yml`). |

### Rutas y protección
| Rutas | Acceso |
|---|---|
| `/api/admin/pendientes`, `/resolver/{id}`, `/limpiar`, `/api/salud`, `/api/setup-webhook` | PIN de administrador (`X-Admin-Pin`; el webhook también admite `?pin=`) |
| Todo lo de Fútbol Asturias (`deporte 6`, `equipos_ast`, `goleadores`) | PIN |
| `/api/telegram-webhook` | Secreto de Telegram (derivado del token) |
| `/api/solicitar-borrado` | Público, validado (≤200 / 500 caracteres, máx. 50 pendientes) |
| `/api/solicitar-grupo`, `/api/seguir-rffm` | Públicos, validados (enlace WhatsApp canónico; grupo existente en el catálogo) |
| Resto (datos, ics, escudos) | Públicos, solo lectura |

### Workflows
| Workflow | Cuándo | Qué hace |
|---|---|---|
| Extracción (`extractor.yml`) | Cron Cloudflare (cada 20 min fin de semana, 2 h entre semana) + GitHub cada 6 h | ECM + Canal, verificación, backup diario, avisos push |
| Datos RFFM (`rffm_datos.yml`) | Cada 3 h | Solo grupos seguidos; verificación; backup diario |
| Datos Asturias (`asturias_datos.yml`) | Cada 3 h | Datos, escudos, campos; verificación; backup semanal |
| Catálogo RFFM (`rffm_catalogo.yml`) | Lunes 03:40 UTC | Competiciones, grupos y equipos; backup semanal |
| Recordatorio / Resumen semanal | Diario 17:00 UTC / lunes 08:30 UTC | Push |
| Prueba de la app / Prueba del servidor | En cada cambio de interfaz / servidor | Playwright y pytest |
| `probar_ecm`, `probar_push`, `probar_worker` | Solo a mano | Diagnóstico |

Todos los de datos: reintentan el push 3 veces y, si fallan, abren un *Issue* «⚠️ Falló: …» que se cierra solo al recuperarse.

## 3. Cambios de esta jornada (16/12/2026)
| Fase | Cambios |
|---|---|
| 1 | PIN en rutas admin; escape del aviso de borrado (XSS); webhook con URL fija y PIN; validación y tope en `solicitar-borrado`; IDs únicos; timeouts; zoom permitido (campos a 16 px en táctil). |
| 2 | Control de calidad + backups RFFM/catálogo/Asturias; versiones fijas; `checkout@v4`; commits con lista explícita; push con reintentos; avisos de fallo por Issues; lectura tolerante de datos incompletos. |
| 3 | Temporada del Canal en `datos_canal_temporada.json`; nombre de caché del service worker automático; las peticiones de administrador no se cachean; Worker: solo servicios push reales y menos escrituras en KV (**pendiente de desplegar**). |
| 4 | Registro de errores (`regErr`, contador en modo admin); 0 `catch` vacíos y 0 `except:` desnudos; escape en listas y tarjetas; `/api/salud`; tests nuevos; verificación TLS con el Worker (con reserva); endpoint de escudos tolerante a fallos de disco (causa de los errores ASGI del 15/12 [H]: `GET /rffm-escudo/…` devolvía 500). |
| 5 | Archivos muertos eliminados; icono *maskable*; este README y documentos. |
| Extra | **Limpieza de copias huérfanas del móvil** al borrar equipos y al abrir la app (antes se acumulaban). |

## 4. Almacenamiento: ¿hay riesgo a futuro?
No puedo garantizar «nunca», pero cada almacén está medido, acotado y vigilado:

| Almacén | Medida actual | Límite | Previsión | Vigilancia |
|---|---|---|---|---|
| Repositorio GitHub | Paquete ≈ 19–25 MB [H]; el historial completo de `datos_liga.json` ocupa solo ≈ 3,7 MB (git guarda diferencias) | Recomendado < 1 GB | ≈ 0,5–1 MB/día [Est] → 180–365 MB/año; unos 3 años hasta el límite recomendado | `/api/salud` avisa a partir de 700 MB |
| Memoria Render (RAM) | 63–130 MB de 512 MB [H] | 512 MB | Crece con los datos: si se siguieran los 301 grupos RFFM, `datos_rffm.json` pasaría de 0,24 a ≈ 24 MB [Est] (sigue cabiendo) | `/api/salud` avisa a partir de 400 MB |
| Disco de Render | Solo caché temporal de escudos (≤ 300 KB cada uno) | Efímero | Se vacía en cada reinicio | — |
| Escudos en el repo | 14 MB, ≈ 730 archivos | — | +1–3 MB por temporada [Est] | — |
| Móvil del usuario (`localStorage`) | ≈ 200 KB por equipo [H]; 6 equipos = 1,2 MB | ≈ 5 MB | Unos 20–25 equipos como máximo [Est]. Se corrigió una fuga: al borrar un equipo quedaban sus copias | Los fallos de almacenamiento llenos ahora se registran (`regErr`) |
| Cloudflare KV (suscripciones push) | Escrituras solo si cambian (antes, en cada apertura) | 1.000 escrituras/día; 100.000 lecturas/día | Cada workflow lee todas las suscripciones: unas 20 ejecuciones/día × N; el límite de lecturas se alcanzaría con ≈ 5.000 suscripciones [Est] | — |
| GitHub Actions | Repositorio público: minutos gratis | — | — | — |

Lo que sí requiere atención humana: revisar `/api/salud` de vez en cuando, y si el repositorio supera 700 MB, sacar `datos_liga.json` del historial o publicarlo comprimido.

## 5. Segunda auditoría: resultado
No quedan hallazgos altos. Comprobado [H]: compilación Python, sintaxis JS (app y Worker), YAML de 11 workflows, JSON válidos, 0 `catch` vacíos, 0 `except:` desnudos, sin interpolaciones de datos sin escapar en `innerHTML` (los textos de datos siempre pasan por `escHtml`), equivalencia exacta del cálculo de jornadas del Canal antes/después del cambio de temporada (503 partidos idénticos), `smoke.js`, `interfaz.js` y `ast.js` en verde.

## 6. Riesgos abiertos (conocidos)
| # | Riesgo | Gravedad | Notas |
|---|---|---|---|
| R1 | PIN de administrador en el código (repositorio público) | Alta si el PIN importa | Decisión tuya: se deja. El acceso a Asturias y a las rutas admin es de cortesía. |
| R2 | ~~Tests del servidor sin ejecutar~~ | Resuelto | Las 15 pruebas del servidor (`pytest`) pasan en GitHub Actions (commit `b0bb3ed`); `smoke.js`, `interfaz.js` y `ast.js` también. |
| R3 | Worker de Cloudflare cambiado en GitHub pero **no desplegado** | Media | Hasta desplegarlo siguen las reglas antiguas (sin lista de servicios push ni ahorro de KV). |
| R4 | `solicitar-grupo` guarda directamente el enlace (el primero que llega ocupa el equipo); la guía dice que pasa por validación de administradores | Media [H] | Solo el borrado requiere aprobación. Si hay abuso, añadir cola de aprobación. |
| R5 | Avisos pendientes de borrado se guardan solo en memoria: un reinicio de Render los pierde (el aviso en Telegram sigue siendo aprobable) | Baja | — |
| R6 | `pip install` sin versiones en los workflows (`requests`, `beautifulsoup4`, `pdfplumber`, `pywebpush`, `pillow`) | Baja–media | Un cambio en una librería puede romper un extractor; el Issue avisaría. |
| R7 | `verify=False` en 5 llamadas de `extractor_canal.py` | Baja | Datos públicos; no se pudo comprobar el certificado de ese sitio desde aquí. |
| R8 | Temporada del Canal: hay que editar `datos_canal_temporada.json` cada verano (la jornada 12 «descolgados» está fija en la interfaz; máximo 11 jornadas) | Media | Ver «Cambio de temporada» en el README. |
| R9 | Tailwind y Font Awesome por CDN: sin Internet o con el CDN caído, la app pierde el estilo | Baja | Decisión tuya: no cambiar. |
| R10 | `/api/grupos_whatsapp` consulta la API de GitHub en cada petición (5.000/hora con token) | Baja [Hip] | Con mucho tráfico habría que cachearlo unos minutos. |
| R11 | Render gratis se apaga tras ~15 min sin visitas (primera petición: 30–60 s). **Ya existe un pinger externo** (IP 91.99.23.109, `GET /ping` cada 10 min, desde ~06:10 hasta ~22:50 UTC cada día; probablemente cron-job.org, sin confirmar). El 16/12 a las 17:30, 17:40 y 17:50 UTC el pinger sí envió, pero recibió 403 / 429 / 429 (rechazo antes de llegar a la app: no hay rastro en los logs de la app); la app se apagó a las 17:37 UTC. Causa del 403/429 sin determinar | Baja [H] | El código de `/ping` y de la app no cambió ese día. Redundancia: cron del Worker `*/10 5-22 * * *` (ver sección 7). Revisar el historial del pinger externo. |

## 7. Acciones pendientes tuyas
1. **Desplegar el Worker** (`cloudflare/ecm-proxy.js`) en Cloudflare (panel → Workers → `ecm-probe` → editar código → pegar → Deploy) o con `wrangler deploy`, y **añadir un cron nuevo** `*/10 5-22 * * *` (Settings → Triggers → Cron Triggers) para mantener despierta la app.
2. **Render > Settings > Build Filters > Ignored Paths**: añadir `docs/**, tests/**, README.md` (ahora cada cambio de esos archivos cuesta un build).
3. Comprobar en GitHub que recibes correo de los *Issues* («Watch» del repositorio → *Issues*).

Nota: no pude abrir la web en producción desde mi entorno; el despliegue en Render figura como *live* y sin errores en los logs tras el arranque, pero conviene que abras la app una vez en modo administrador y pulses el icono de avisos.

## 8. Cómo meterle mano en el futuro
1. Clonar el repositorio y leer el `README.md`.
2. Ejecutar `node tests/smoke.js` y `node tests/interfaz.js` (necesitan `npm i playwright`) antes de tocar la interfaz.
3. Cambiar `main.py`/`index.html` en un solo commit y esperar al build de Render; comprobar `/api/datos-estado` y `/api/salud`.
4. Datos que no actualizan: *Actions* → workflow correspondiente → *Run workflow*. Si hay un Issue abierto, leer el motivo; si el cambio de datos es legítimo, relanzar con **Forzar**.
5. Rollback de datos: `datos_*_backup.json`; en Render, variable `DATOS_DESDE_GITHUB=0` para usar solo los archivos desplegados.

## v1.08.00 · Nueva interfaz (16/12/2026)
- Diseño único (el Clásico se retiró). Estilos en `static/diseno-b.css`, enlazado desde `index.html`; tipografía Barlow / Barlow Condensed.
- Colores por competición: ECM verde azulado, Canal azul, RFFM rojo, Asturias ámbar; fondo y superficies neutras en gris; modos claro y oscuro.
- Fondo y cabeceras animados (solo CSS; se desactivan con «reducir movimiento»).
- Copia del diseño anterior: commit `cf77cdf` (etiqueta local `diseno-clasico`; el servidor rechazó subir la etiqueta).
