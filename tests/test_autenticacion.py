import os
import sqlite3
import tempfile
import time
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from autenticacion import COOKIE
from db_support import preparar_para_api
from migrations.auth_v1 import migrar, reservar_boda
from migrations.multiusuario_v1 import huella_archivo
from security import huella_token
from storage import conexion

PASSWORD = "Una frase para mi boda 2026"


class AutenticacionTests(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = str(Path(temporal.name) / "auth.db")
        preparar_para_api(self.ruta, crear_miembro=False)
        entorno = patch.dict(
            os.environ,
            {
                "WEDDING_DB_PATH": self.ruta,
                "WEDDING_REQUIRE_EMAIL_VERIFICATION": "true",
            },
        )
        entorno.start()
        self.addCleanup(entorno.stop)
        self.correos = []
        correo = patch(
            "correo.enviar_correo", side_effect=lambda *args: self.correos.append(args)
        )
        correo.start()
        self.addCleanup(correo.stop)
        self.client = self.cliente()

    def cliente(self):
        cliente = TestClient(main.app)
        cliente.__enter__()
        self.addCleanup(cliente.__exit__, None, None, None)
        cliente.headers["Content-Type"] = "application/json"
        return cliente

    def registrar(self, email="ana@example.com", cliente=None):
        cliente = cliente or self.client
        r = cliente.post(
            "/auth/registro",
            json={"nombre": "Ana", "email": email, "password": PASSWORD},
        )
        self.assertEqual(r.status_code, 202, r.text)
        token = re.search(r"#verificar=([A-Za-z0-9_-]{43})", self.correos[-1][2]).group(
            1
        )
        r = cliente.post("/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        cliente.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        self.assertEqual(
            cliente.post("/auth/verificar", json={"token": token}).status_code, 200
        )
        return cliente

    def crear_boda(self, cliente=None):
        r = (cliente or self.client).post("/bodas", json={"nombre": "Nuestra boda"})
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()["id"]

    def invitar(self, email, rol="pareja", permisos=None):
        r = self.client.post(
            "/accesos/invitaciones",
            json={"email": email, "rol": rol, "permisos": permisos or {}},
        )
        self.assertEqual(r.status_code, 201, r.text)
        return r.json()

    def unirse(self, cliente, invitacion):
        r = cliente.post("/bodas/unirse", json={"codigo": invitacion["codigo"]})
        self.assertEqual(r.status_code, 200, r.text)
        return r

    def test_sin_sesion_no_hay_datos_y_paginas_redirigen(self):
        for ruta in [
            "/invitados",
            "/mesas",
            "/mesas/invitados",
            "/objetos-salon",
            "/salon/config",
            "/presupuesto",
            "/proveedores",
            "/checklist",
            "/auth/me",
            "/accesos",
        ]:
            self.assertEqual(self.client.get(ruta).status_code, 401, ruta)
        for ruta in ["/", "/mesas/vista", "/cuenta", "/presupuesto/vista"]:
            r = self.client.get(ruta, follow_redirects=False)
            self.assertEqual((r.status_code, r.headers["location"]), (303, "/login"))
        self.assertEqual(self.client.get("/login").status_code, 200)

    def test_registro_password_hash_cookie_y_boda_legacy_no_asignada(self):
        r = self.client.post(
            "/auth/registro",
            json={
                "nombre": " Ana ",
                "email": " ANA@EXAMPLE.COM ",
                "password": PASSWORD,
            },
        )
        self.assertEqual(r.status_code, 202)
        self.assertNotIn("set-cookie", r.headers)
        r = self.client.post(
            "/auth/login", json={"email": "ana@example.com", "password": PASSWORD}
        )
        self.assertIn("HttpOnly", r.headers["set-cookie"])
        self.assertIn("SameSite=lax", r.headers["set-cookie"])
        me = self.client.get("/auth/me").json()
        self.assertEqual(me["usuario"]["email"], "ana@example.com")
        self.assertEqual((me["bodas"], me["boda_actual"]), ([], None))
        self.assertEqual(self.client.get("/invitados").status_code, 403)
        with conexion() as db:
            h = db.execute("SELECT password_hash FROM usuarios").fetchone()[0]
            self.assertTrue(h.startswith("scrypt$131072$8$1$"))
            self.assertNotIn(PASSWORD, h)
            self.assertNotEqual(
                db.execute("SELECT token_hash FROM sesiones").fetchone()[0],
                self.client.cookies[COOKIE],
            )
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM membresias").fetchone()[0], 0
            )
        duplicado = self.client.post(
            "/auth/registro",
            json={"nombre": "Ana", "email": "ana@example.com", "password": PASSWORD},
        )
        self.assertEqual(duplicado.status_code, 202)
        self.assertNotIn("set-cookie", duplicado.headers)

    def test_login_logout_csrf_vencimiento_y_origen(self):
        self.registrar()
        token_anterior = self.client.cookies[COOKIE]
        sin_csrf = self.cliente()
        sin_csrf.cookies.update(self.client.cookies)
        self.assertEqual(sin_csrf.post("/auth/logout").status_code, 403)
        self.assertEqual(
            self.client.post(
                "/bodas",
                json={"nombre": "X"},
                headers={"Origin": "https://otro.example"},
            ).status_code,
            403,
        )
        self.assertEqual(self.client.post("/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        robado = self.cliente()
        robado.cookies.set(COOKIE, token_anterior)
        self.assertEqual(robado.get("/auth/me").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/auth/login",
                json={"email": "ana@example.com", "password": "incorrecta"},
            ).status_code,
            401,
        )
        r = self.client.post(
            "/auth/login", json={"email": "ana@example.com", "password": PASSWORD}
        )
        self.assertEqual(r.status_code, 200)
        self.assertNotEqual(self.client.cookies[COOKIE], token_anterior)
        with conexion() as db:
            db.execute("UPDATE sesiones SET vence_en=0")
        self.assertEqual(self.client.get("/auth/me").status_code, 401)

    def test_reserva_legacy_exige_email_codigo_y_solo_una_vez(self):
        codigo = reservar_boda(self.ruta, "duena@example.com")
        self.assertEqual(len(codigo), 8)
        self.registrar("duena@example.com")
        self.assertTrue(self.client.get("/auth/me").json()["tiene_boda_reservada"])
        tercero = self.registrar("otro@example.com", self.cliente())
        self.assertEqual(
            tercero.post("/bodas/unirse", json={"codigo": codigo}).status_code, 404
        )
        self.assertEqual(
            self.client.post("/bodas/unirse", json={"codigo": "x" * 43}).status_code,
            404,
        )
        legible = " " + codigo[:4].lower() + "-" + codigo[4:].lower() + " "
        self.assertEqual(
            self.client.post("/bodas/unirse", json={"codigo": legible}).status_code, 200
        )
        self.assertEqual(self.client.get("/auth/me").json()["boda_actual"]["id"], 1)
        self.assertEqual(
            self.client.post("/bodas/unirse", json={"codigo": codigo}).status_code, 404
        )
        with conexion() as db:
            self.assertEqual(
                db.execute(
                    "SELECT COUNT(*) FROM membresias WHERE boda_id=1"
                ).fetchone()[0],
                1,
            )
            self.assertNotEqual(
                db.execute("SELECT codigo_hash FROM accesos_iniciales").fetchone()[0],
                codigo,
            )

    def test_bodas_privadas_seleccion_y_proteccion_pestanas(self):
        self.registrar()
        boda = self.crear_boda()
        self.client.post("/invitados", json={"nombre": "Privada", "apellido": "Uno"})
        otra = self.registrar("otra@example.com", self.cliente())
        segunda = self.crear_boda(otra)
        self.assertNotEqual(boda, segunda)
        self.assertEqual(otra.get("/invitados").json(), [])
        self.assertEqual(otra.post(f"/bodas/{boda}/seleccionar").status_code, 404)
        self.assertEqual(len(otra.get("/auth/me").json()["bodas"]), 1)
        tercera = self.crear_boda()
        self.assertEqual(self.client.get("/invitados").json(), [])
        r = self.client.post(
            "/invitados",
            json={"nombre": "Incorrecta", "apellido": "Boda"},
            headers={"X-Wedding-ID": str(boda)},
        )
        self.assertEqual(r.status_code, 409)
        self.assertEqual(
            self.client.post(f"/bodas/{boda}/seleccionar").status_code, 200
        )
        self.assertEqual(self.client.get("/invitados").json()[0]["nombre"], "Privada")

    def test_pareja_comparte_datos_completos_y_limite_dos(self):
        self.registrar()
        self.crear_boda()
        invitacion = self.invitar("pareja@example.com")
        pareja = self.registrar("pareja@example.com", self.cliente())
        self.unirse(pareja, invitacion)
        self.assertTrue(
            all(
                n == "editar"
                for n in pareja.get("/auth/me").json()["permisos"].values()
            )
        )
        self.assertEqual(
            pareja.post("/checklist/tareas", json={"titulo": "Compartida"}).status_code,
            201,
        )
        self.assertEqual(
            self.client.get("/checklist").json()[0]["titulo"], "Compartida"
        )
        self.assertEqual(
            self.client.post(
                "/accesos/invitaciones",
                json={"email": "tercero@example.com", "rol": "pareja"},
            ).status_code,
            409,
        )
        self.assertEqual(
            pareja.post(
                "/bodas/unirse", json={"codigo": invitacion["codigo"]}
            ).status_code,
            404,
        )

    def test_planner_permisos_lectura_edicion_revocacion_en_vivo(self):
        self.registrar()
        self.crear_boda()
        inv = self.invitar(
            "planner@example.com",
            "planner",
            {"invitados": "ver", "checklist": "editar", "mesas": "ver"},
        )
        planner = self.registrar("planner@example.com", self.cliente())
        self.unirse(planner, inv)
        self.assertEqual(planner.get("/invitados").status_code, 200)
        self.assertEqual(
            planner.post(
                "/invitados", json={"nombre": "No", "apellido": "Puede"}
            ).status_code,
            403,
        )
        self.assertEqual(planner.get("/proveedores").status_code, 403)
        self.assertEqual(planner.get("/presupuesto").status_code, 403)
        self.assertEqual(
            planner.post("/checklist/tareas", json={"titulo": "Puede"}).status_code, 201
        )
        self.assertEqual(planner.get("/accesos").status_code, 403)
        self.assertEqual(
            planner.post(
                "/accesos/invitaciones",
                json={"email": "hacker@example.com", "rol": "pareja"},
            ).status_code,
            403,
        )
        miembro = next(
            m
            for m in self.client.get("/accesos").json()["miembros"]
            if m["rol"] == "planner"
        )
        r = self.client.put(
            f"/accesos/miembros/{miembro['id']}/permisos",
            json={"proveedores": "editar"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(planner.get("/invitados").status_code, 403)
        self.assertEqual(
            planner.post(
                "/proveedores", json={"nombre": "Permitido", "categoria": "otros"}
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.delete(f"/accesos/miembros/{miembro['id']}").status_code, 200
        )
        self.assertEqual(planner.get("/proveedores").status_code, 409)
        self.assertEqual(planner.get("/auth/me").json()["bodas"], [])
        nueva = self.invitar("planner@example.com", "planner", {"checklist": "ver"})
        self.unirse(planner, nueva)
        self.assertEqual(planner.get("/checklist").status_code, 200)
        self.assertEqual(planner.get("/proveedores").status_code, 403)
        self.assertEqual(
            planner.post(
                "/checklist/tareas", json={"titulo": "No puede editar"}
            ).status_code,
            403,
        )

    def test_mes_asientos_sin_acceso_a_datos_privados_de_invitados(self):
        self.registrar()
        self.crear_boda()
        g = self.client.post(
            "/invitados",
            json={
                "nombre": "Persona",
                "apellido": "Privada",
                "telefono": "123",
                "restriccion_alimentaria": "Nota sensible",
            },
        ).json()["invitado"]["id"]
        m = self.client.post(
            "/mesas", json={"nombre": "Mesa", "forma": "redonda", "capacidad": 8}
        ).json()["mesa"]["id"]
        inv = self.invitar("asientos@example.com", "planner", {"mesas": "editar"})
        planner = self.registrar("asientos@example.com", self.cliente())
        self.unirse(planner, inv)
        self.assertEqual(planner.get("/invitados").status_code, 403)
        datos = planner.get("/mesas/invitados").json()[0]
        self.assertEqual(datos["id"], g)
        for campo in ["telefono", "restriccion_alimentaria", "grupo"]:
            self.assertNotIn(campo, datos)
        self.assertEqual(
            planner.patch(f"/invitados/{g}/mesa", json={"mesa_id": m}).status_code, 200
        )
        self.assertEqual(
            planner.patch(
                f"/invitados/{g}/datos", json={"nombre": "No", "apellido": "Puede"}
            ).status_code,
            403,
        )

    def test_invitacion_invalida_email_vencida_revocada_y_codigo_no_expuesto(self):
        self.registrar()
        self.crear_boda()
        inv = self.invitar("destino@example.com", "planner")
        otro = self.registrar("otro@example.com", self.cliente())
        destino = self.registrar("destino@example.com", self.cliente())
        self.assertEqual(
            otro.post("/bodas/unirse", json={"codigo": inv["codigo"]}).status_code, 404
        )
        listado = self.client.get("/accesos").text
        self.assertNotIn(inv["codigo"], listado)
        self.assertNotIn("codigo_hash", listado)
        with conexion() as db:
            db.execute("UPDATE invitaciones SET vence_en='2000-01-01T00:00:00+00:00'")
        self.assertEqual(
            destino.post("/bodas/unirse", json={"codigo": inv["codigo"]}).status_code,
            404,
        )
        inv2 = self.invitar("destino@example.com", "planner")
        self.assertEqual(
            self.client.delete(f"/accesos/invitaciones/{inv2['id']}").status_code, 200
        )
        self.assertEqual(
            destino.post("/bodas/unirse", json={"codigo": inv2["codigo"]}).status_code,
            404,
        )

    def test_limite_intentos_y_login_no_distingue_usuarios(self):
        for n in range(11):
            r = self.client.post(
                "/auth/login",
                json={"email": "nadie@example.com", "password": "incorrecta"},
            )
            self.assertEqual(r.status_code, 401 if n < 10 else 429)
        self.assertNotIn("password", r.text)

    def test_hashes_distintos_y_password_validation(self):
        self.registrar()
        self.registrar("otra@example.com", self.cliente())
        with conexion() as db:
            hashes = [
                fila[0] for fila in db.execute("SELECT password_hash FROM usuarios")
            ]
        self.assertNotEqual(hashes[0], hashes[1])
        self.assertEqual(
            self.client.post(
                "/auth/registro",
                json={"nombre": "Ana", "email": "mal", "password": "corta"},
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post(
                "/auth/login",
                data="email=x",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            ).status_code,
            415,
        )

    def test_migracion_repetida_no_reescribe_y_reserva_no_reemplaza(self):
        antes = huella_archivo(self.ruta)
        self.assertEqual(migrar(self.ruta)["estado"], "ya_aplicada")
        self.assertEqual(huella_archivo(self.ruta), antes)
        codigo = reservar_boda(self.ruta, "duena@example.com")
        with self.assertRaises(sqlite3.IntegrityError):
            reservar_boda(self.ruta, "otra@example.com")
        with conexion() as db:
            self.assertEqual(
                db.execute("SELECT codigo_hash FROM accesos_iniciales").fetchone()[0],
                huella_token(codigo),
            )
