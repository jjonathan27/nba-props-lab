"""Arranca la app local:  python run.py   (abre http://127.0.0.1:8765)"""
import socket
import sys
import threading
import webbrowser

import uvicorn

PORT = 8765
URL = f"http://127.0.0.1:{PORT}"


def _port_busy() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # consola de Windows: acentos sin errores
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    if _port_busy():  # ya estaba abierta (otra ventana): solo abre el navegador
        print(f"La app ya está corriendo. Abriendo {URL}")
        webbrowser.open(URL)
        sys.exit(0)
    print(f"NBA Props Lab en {URL}  ·  deja esta ventana abierta (la app se actualiza sola cada 10 min)")
    threading.Timer(1.5, lambda: webbrowser.open(URL)).start()
    uvicorn.run("backend.api:app", host="127.0.0.1", port=PORT, reload=False, log_level="warning")
