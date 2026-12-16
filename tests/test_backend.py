"""Pruebas del servidor (FastAPI). Se ejecutan en GitHub Actions: pytest tests/ -q
Usan los JSON del repositorio (DATOS_DESDE_GITHUB=0), sin red."""
import os
import sys

os.environ["DATOS_DESDE_GITHUB"] = "0"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi.testclient import TestClient

import main

c = TestClient(main.app)
PIN = {"X-Admin-Pin": main._ADMIN_PIN}


@pytest.fixture(autouse=True)
def limpio():
    main.SOLICITUDES_PENDIENTES.clear()
    main._AVISO_SEQ = 0
    yield


def test_rutas_admin_exigen_pin():
    assert c.get("/api/admin/pendientes").status_code == 403
    assert c.post("/api/admin/limpiar").status_code == 403
    assert c.post("/api/admin/resolver/1", json={"accion": "aprobar"}).status_code == 403
    assert c.get("/api/admin/pendientes", headers=PIN).status_code == 200
    assert c.get("/api/admin/pendientes", headers={"X-Admin-Pin": "ñ😀".encode("utf-8")}).status_code == 403


def test_solicitar_borrado_valida_entrada():
    assert c.post("/api/solicitar-borrado", json={}).status_code == 422
    assert c.post("/api/solicitar-borrado", json={"equipo": 123, "motivo": "x"}).status_code == 422
    assert c.post("/api/solicitar-borrado", json={"equipo": "  "}).status_code == 400
    assert c.post("/api/solicitar-borrado", json={"equipo": "x" * 201}).status_code == 400
    r = c.post("/api/solicitar-borrado", json={"equipo": "A", "motivo": "m" * 9999})
    assert r.status_code == 200
    assert len(main.SOLICITUDES_PENDIENTES[0]["detalles"]["motivo"]) == 500


def test_ids_de_avisos_no_se_repiten_y_hay_tope():
    for i in range(3):
        c.post("/api/solicitar-borrado", json={"equipo": f"E{i}"})
    c.post("/api/admin/resolver/1", json={"accion": "rechazar"}, headers=PIN)
    c.post("/api/solicitar-borrado", json={"equipo": "N"})
    ids = [a["id"] for a in c.get("/api/admin/pendientes", headers=PIN).json()["avisos"]]
    assert ids == [2, 3, 4]
    for i in range(60):
        r = c.post("/api/solicitar-borrado", json={"equipo": f"Z{i}"})
        if r.status_code == 429:
            break
    assert r.status_code == 429 and len(main.SOLICITUDES_PENDIENTES) == main.MAX_PENDIENTES


def test_webhook_exige_pin_y_no_usa_host():
    assert c.get("/api/setup-webhook").status_code == 403
    assert c.get("/api/setup-webhook?pin=mal").status_code == 403
    r = c.get("/api/setup-webhook", headers={**PIN, "host": "evil.example"})
    assert r.status_code == 200 and "evil" not in r.text


def test_telegram_webhook_exige_secreto():
    assert c.post("/api/telegram-webhook", json={}).status_code == 403


def test_enlaces_whatsapp():
    assert main.normalizar_enlace_whatsapp("https://chat.whatsapp.com/ABCDEFGHIJKLMNOPQR") == "https://chat.whatsapp.com/ABCDEFGHIJKLMNOPQR"
    assert main.normalizar_enlace_whatsapp("https://evil.com/chat.whatsapp.com/ABCDEFGHIJKLMNOPQR") is None
    assert c.post("/api/solicitar-grupo", json={"equipo": "A", "url": "https://evil.com"}).status_code == 400


def test_ics():
    r = c.get("/api/ics", params={"titulo": "A vs B", "fecha": "2026-12-20T10:00:00", "lugar": "Campo, X"})
    assert r.status_code == 200 and "BEGIN:VEVENT" in r.text and "TRIGGER:-PT1440M" in r.text
    assert c.get("/api/ics", params={"titulo": "a", "fecha": "mal", "lugar": "x"}).status_code == 400
    assert c.get("/api/ics", params={"titulo": "a", "fecha": "2026-12-20T10:00:00", "lugar": "x", "margen": "abc"}).status_code == 422


def test_datos_deportes():
    assert c.get("/api/competiciones/2").status_code == 200
    assert c.get("/api/competiciones/5").status_code == 200
    assert c.get("/api/competiciones/6").status_code == 403
    assert c.get("/api/competiciones/6", headers=PIN).status_code == 200
    assert c.get("/api/calendario/2/999/0/0/0").json()["jornadas"] == []
    assert c.get("/api/resultados/6/70001/0/1").status_code == 403
    assert c.get("/api/clasificacion/9/1/1/1").json() == []


def test_canal_usa_temporada_configurable():
    t = main._temporada_canal()
    assert t["anio_fin"] == t["anio_inicio"] + 1 and t["jornadas"]
    assert main.corregir_anio("2000-10-05T10:00:00", t).startswith(str(t["anio_inicio"]))
    assert main.corregir_anio("2000-02-05T10:00:00", t).startswith(str(t["anio_fin"]))
    otra = {"anio_inicio": 2030, "anio_fin": 2031, "mes_corte": 7, "jornadas": {"2030-09-01": 1}}
    assert main.corregir_anio("2000-10-05T10:00:00", otra).startswith("2030")
    partidos = [{"FechaHora": "2000-09-26T10:00:00", "EquipoLocal": "A", "EquipoVisitante": "B"}]
    fin, _ = main.calcular_jornadas_canal(partidos, "X")
    assert fin[0]["NumeroJornada"] == 1


def test_escudos_no_permiten_rutas_raras():
    assert c.get("/ast-escudo/..%2Fmain.py").status_code in (404, 422)
    assert c.get("/rffm-escudo/zzzz.png").status_code == 404


def test_salud_solo_admin():
    assert c.get("/api/salud").status_code == 403
    r = c.get("/api/salud", headers=PIN)
    assert r.status_code == 200
    j = r.json()
    assert {"alertas", "fuentes", "memoria_pico_mb", "avisos_pendientes"} <= set(j)
    assert j["fuentes"]["liga"]["tiene_datos"]


def test_service_worker_con_version_automatica():
    r = c.get("/sw.js")
    assert r.status_code == 200 and "const CACHE_NAME = 'liga-futbol-" in r.text
    assert r.headers.get("service-worker-allowed") == "/"
