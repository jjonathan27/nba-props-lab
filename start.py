"""Arranque multiplataforma (Windows, macOS, Linux).

    python start.py           -> instala lo necesario (solo la 1.ª vez) y abre la app
    python start.py verify    -> Fase 0: verifica las fuentes de datos
    python start.py demo      -> app con datos de demostración (sin internet)
    python start.py test      -> pruebas automáticas

Solo requiere Python 3.10 o superior. No necesita Node ni Docker.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
IS_WIN = os.name == "nt"
PY = VENV / ("Scripts/python.exe" if IS_WIN else "bin/python")
STAMP = VENV / ".deps_ok"


def ensure_env() -> None:
    if sys.version_info < (3, 10):
        sys.exit(f"Se necesita Python 3.10 o superior (tienes {sys.version.split()[0]}).")
    if not PY.exists():
        print("Creando entorno virtual (.venv)…")
        venv.EnvBuilder(with_pip=True).create(VENV)
    req = ROOT / "requirements.txt"
    if not STAMP.exists() or STAMP.stat().st_mtime < req.stat().st_mtime:
        print("Instalando dependencias (solo la primera vez, ~1 min)…")
        subprocess.check_call([str(PY), "-m", "pip", "install", "-q", "--upgrade", "pip"])
        subprocess.check_call([str(PY), "-m", "pip", "install", "-q", "-r", str(req)])
        STAMP.write_text("ok")
    env_file = ROOT / ".env"
    if not env_file.exists():
        shutil.copy(ROOT / ".env.example", env_file)


def run(args: list[str], extra_env: dict | None = None) -> int:
    env = {**os.environ, **(extra_env or {})}
    return subprocess.call([str(PY), *args], cwd=ROOT, env=env)


def main() -> None:
    ensure_env()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "app"
    if cmd == "verify":
        sys.exit(run(["scripts/verify_sources.py"]))
    if cmd == "test":
        sys.exit(run(["-m", "pytest", "-q", "tests"]))
    if cmd == "demo":
        run(["scripts/make_demo_data.py"])
        sys.exit(run(["run.py"], {"NBA_PROPS_DB": str(ROOT / "data" / "demo.sqlite")}))
    sys.exit(run(["run.py"]))


if __name__ == "__main__":
    main()
