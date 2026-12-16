"""Pruebas de extractor_control.py: rechaza datos vacíos o que pierden demasiado y restaura la versión anterior."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import extractor_control as ec


def _repo(tmp_path, datos):
    def git(*a): subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q"); git("config", "user.email", "t@t"); git("config", "user.name", "t")
    (tmp_path / "datos_asturias.json").write_text(json.dumps(datos))
    git("add", "."); git("commit", "-qm", "base")
    return tmp_path


def _datos(grupos, partidos):
    return {"resultados": {f"g{i}": [{"p": j} for j in range(partidos)] for i in range(grupos)}}


def test_acepta_datos_parecidos_y_rechaza_perdidas(tmp_path, monkeypatch):
    _repo(tmp_path, _datos(10, 10))
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FORZAR", raising=False)
    (tmp_path / "datos_asturias.json").write_text(json.dumps(_datos(10, 9)))
    assert ec.verificar("datos_asturias.json", "asturias") == 0
    (tmp_path / "datos_asturias.json").write_text(json.dumps(_datos(3, 10)))
    assert ec.verificar("datos_asturias.json", "asturias") == 1
    assert json.loads((tmp_path / "datos_asturias.json").read_text()) == _datos(10, 10)   # restaurado


def test_rechaza_vacio_y_forzar(tmp_path, monkeypatch):
    _repo(tmp_path, _datos(4, 4))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "datos_asturias.json").write_text("{}")
    monkeypatch.delenv("FORZAR", raising=False)
    assert ec.verificar("datos_asturias.json", "asturias") == 1
    (tmp_path / "datos_asturias.json").write_text(json.dumps(_datos(1, 1)))
    monkeypatch.setenv("FORZAR", "1")
    assert ec.verificar("datos_asturias.json", "asturias") == 0


def test_backup_renueva_por_dias(tmp_path, monkeypatch):
    _repo(tmp_path, _datos(2, 2))
    monkeypatch.chdir(tmp_path)
    assert ec.backup("datos_asturias.json", "b.json", "asturias", 7) == 0
    b = json.loads((tmp_path / "b.json").read_text())
    assert "_backup_fecha" in b and len(b["resultados"]) == 2
    antes = (tmp_path / "b.json").stat().st_mtime_ns
    ec.backup("datos_asturias.json", "b.json", "asturias", 7)
    assert (tmp_path / "b.json").stat().st_mtime_ns == antes   # sigue al día: no se reescribe
