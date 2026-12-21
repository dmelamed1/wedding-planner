"""Cuotas persistentes y cupos de scrypt compartidos entre procesos."""
import ipaddress
import secrets
import time
from contextlib import contextmanager

from fastapi import HTTPException
from security import huella_token
from storage import conexion


def ip_cliente(request):
    # Sólo la IP entregada por ASGI; no se confía en headers enviados por clientes.
    valor = request.client.host if request.client else "local"
    try:
        ip = ipaddress.ip_address(valor)
        if ip.version == 6:
            return str(ipaddress.ip_network(f"{ip}/64", strict=False))
        return str(ip)
    except ValueError:
        return valor


def limitar(request, operacion, email=""):
    ahora = int(time.time())
    ip = ip_cliente(request)
    if operacion == "http":
        cuotas = [
            (f"{operacion}:ip:{ip}", 120, 900),
            (f"{operacion}:global", 3000, 900),
        ]
    elif operacion == "registro":
        cuotas = [
            (f"{operacion}:ip:{ip}", 10, 3600),
            (f"{operacion}:global", 100, 3600),
        ]
        if email:
            cuotas.append((f"{operacion}:cuenta:{email}", 3, 3600))
    elif operacion in ("recuperar", "reenviar"):
        cuotas = [
            (f"{operacion}:ip:{ip}", 20, 3600),
            (f"{operacion}:global", 100, 3600),
        ]
        if email:
            cuotas += [
                (f"{operacion}:cuenta:{email}", 3, 3600),
                (f"{operacion}:pausa:{email}", 1, 60),
            ]
    else:
        cuotas = [(f"{operacion}:ip:{ip}", 60, 900), (f"{operacion}:global", 300, 900)]
        if email:
            cuotas += [
                (f"{operacion}:cuenta-ip:{ip}:{email}", 10, 900),
                (f"{operacion}:cuenta:{email}", 20, 900),
            ]
    espera = 0
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM intentos_acceso WHERE ventana<?", (ahora - 86400,))
        estados = []
        for clave, maximo, ventana in cuotas:
            clave = huella_token(clave)
            fila = db.execute(
                "SELECT ventana,cantidad FROM intentos_acceso WHERE clave_hash=?",
                (clave,),
            ).fetchone()
            vigente = fila is not None and fila["ventana"] > ahora - ventana
            if vigente and fila["cantidad"] >= maximo:
                espera = max(espera, fila["ventana"] + ventana - ahora)
            estados.append((clave, fila, vigente))
        # Un intento rechazado no extiende bloqueos ni agota otros presupuestos.
        if not espera:
            for clave, fila, vigente in estados:
                if vigente:
                    db.execute(
                        "UPDATE intentos_acceso SET cantidad=cantidad+1 WHERE clave_hash=?",
                        (clave,),
                    )
                else:
                    db.execute(
                        "INSERT OR REPLACE INTO intentos_acceso VALUES (?,?,1)",
                        (clave, ahora),
                    )
    if espera:
        raise HTTPException(
            429,
            "Demasiados intentos. Esperá unos minutos antes de volver a intentar.",
            headers={"Retry-After": str(max(1, espera))},
        )


@contextmanager
def trabajo_costoso():
    propietario = secrets.token_hex(16)
    ahora = int(time.time())
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM trabajos_auth WHERE vence_en<=?", (ahora,))
        usados = {fila[0] for fila in db.execute("SELECT slot FROM trabajos_auth")}
        slot = next((n for n in (1, 2) if n not in usados), None)
        if slot is None:
            raise HTTPException(
                503,
                "El acceso está ocupado. Volvé a intentar en unos segundos.",
                headers={"Retry-After": "3"},
            )
        db.execute(
            "INSERT INTO trabajos_auth VALUES (?,?,?)", (slot, propietario, ahora + 120)
        )
    try:
        yield
    finally:
        with conexion() as db:
            db.execute("DELETE FROM trabajos_auth WHERE propietario=?", (propietario,))
