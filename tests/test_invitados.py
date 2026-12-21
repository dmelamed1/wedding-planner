import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from db_support import preparar_para_api, autenticar_cliente
from database import preparar_base


class InvitadosTests(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = str(Path(temporal.name) / "invitados.db")
        with closing(sqlite3.connect(self.ruta)) as db, db:
            db.execute(
                """CREATE TABLE invitados (
                id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, apellido TEXT NOT NULL,
                telefono TEXT, estado TEXT NOT NULL DEFAULT 'pendiente',
                restriccion_alimentaria TEXT, grupo TEXT, mesa_id INTEGER
            )"""
            )
            db.execute(
                "INSERT INTO invitados VALUES (42, 'Ana', 'Pérez', '1234', 'confirmado', 'Vegetariana', 'Familia', 7)"
            )
            db.execute(
                """CREATE TABLE mesas (id INTEGER PRIMARY KEY, nombre TEXT,
                forma TEXT, capacidad INTEGER, x REAL, y REAL)"""
            )
            db.execute("INSERT INTO mesas VALUES (7, 'Mesa 1', 'redonda', 2, 100, 100)")
        conectar = sqlite3.connect
        parche = patch(
            "main.sqlite3.connect",
            side_effect=lambda ruta, *a, **kw: conectar(
                self.ruta if ruta == "wedding.db" else ruta, *a, **kw
            ),
        )
        parche.start()
        self.addCleanup(parche.stop)
        preparar_para_api(self.ruta)
        self.client = TestClient(main.app)
        self.client.__enter__()
        autenticar_cliente(self.client, self.ruta)
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_migracion_conserva_invitados_y_asignaciones(self):
        anterior = self.client.get("/invitados").json()[0]
        self.assertEqual(
            anterior,
            {
                "id": 42,
                "nombre": "Ana",
                "apellido": "Pérez",
                "telefono": "1234",
                "estado": "confirmado",
                "restriccion_alimentaria": "Vegetariana",
                "grupo": "Familia",
                "mesa_id": 7,
                "de_parte_de": "sin_definir",
            },
        )
        preparar_base(self.ruta)
        self.assertEqual(self.client.get("/invitados").json(), [anterior])

    def test_crear_y_editar_de_parte_de_persiste(self):
        for parte in ("novio", "novia"):
            respuesta = self.client.post(
                "/invitados",
                json={"nombre": "Luis", "apellido": "López", "de_parte_de": parte},
            )
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.json()["invitado"]["de_parte_de"], parte)
        datos = {
            "nombre": "Ana",
            "apellido": "Pérez",
            "telefono": "1234",
            "restriccion_alimentaria": "Vegetariana",
        }
        self.assertEqual(
            self.client.patch(
                "/invitados/42/datos", json={**datos, "de_parte_de": "novia"}
            ).status_code,
            200,
        )
        # Los clientes que omitan el campo al editar conservan la selección existente.
        self.client.patch("/invitados/42/datos", json=datos)
        preparar_base(self.ruta)
        invitada = next(
            i for i in self.client.get("/invitados").json() if i["id"] == 42
        )
        self.assertEqual(
            (invitada["de_parte_de"], invitada["mesa_id"], invitada["grupo"]),
            ("novia", 7, "Familia"),
        )

    def test_valida_el_lado_y_acepta_invitados_sin_definir(self):
        datos = {"nombre": "Juan", "apellido": "Díaz"}
        self.assertEqual(
            self.client.post(
                "/invitados", json={**datos, "de_parte_de": "otro"}
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.patch(
                "/invitados/42/datos", json={**datos, "de_parte_de": "otro"}
            ).status_code,
            422,
        )
        creado = self.client.post("/invitados", json=datos).json()["invitado"]
        self.assertEqual(creado["de_parte_de"], "sin_definir")

    def test_asignar_mesa_conserva_el_lado_y_respeta_la_capacidad(self):
        ids = []
        for parte in ("novio", "novia"):
            invitado = self.client.post(
                "/invitados",
                json={"nombre": "Juan", "apellido": "Díaz", "de_parte_de": parte},
            ).json()["invitado"]
            ids.append(invitado["id"])
        self.assertEqual(
            self.client.patch(
                f"/invitados/{ids[0]}/mesa", json={"mesa_id": 7}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(
                f"/invitados/{ids[1]}/mesa", json={"mesa_id": 7}
            ).status_code,
            400,
        )
        invitado = next(
            i for i in self.client.get("/invitados").json() if i["id"] == ids[0]
        )
        self.assertEqual((invitado["mesa_id"], invitado["de_parte_de"]), (7, "novio"))

    def test_formulario_y_modulos_servidos(self):
        pagina = self.client.get("/").text
        self.assertIn('id="de-parte-de"', pagina)
        self.assertIn('id="filtrar-parte"', pagina)
        for archivo in ("script.js", "mesas.js", "invitados-core.js"):
            respuesta = self.client.get("/static/" + archivo)
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
