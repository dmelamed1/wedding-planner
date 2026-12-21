import sqlite3
import tempfile
import unittest
import re
from pathlib import Path
from unittest.mock import patch
from contextlib import closing, contextmanager

from fastapi.testclient import TestClient

import main
from db_support import preparar_para_api, autenticar_cliente
from salon_database import MIGRACION_METROS, PIXELES_POR_METRO, preparar_salon


@contextmanager
def base(ruta):
    with closing(sqlite3.connect(ruta)) as db, db:
        yield db


def crear_base_antigua(ruta, ancho=220, alto=150):
    with base(ruta) as db:
        db.execute(
            """CREATE TABLE objetos_salon (
            id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, tipo TEXT NOT NULL,
            x REAL NOT NULL, y REAL NOT NULL, ancho REAL NOT NULL, alto REAL NOT NULL
        )"""
        )
        db.execute(
            "INSERT INTO objetos_salon VALUES (7, ?, ?, 110, 80, ?, ?)",
            ("Pista existente", "pista", ancho, alto),
        )


class MigracionSalonTests(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        self.ruta = str(Path(self.temporal.name) / "salon.db")

    def test_conserva_dimensiones_visuales_datos_y_no_reconvierte(self):
        crear_base_antigua(self.ruta)
        preparar_salon(self.ruta)
        with base(self.ruta) as db:
            fila = db.execute("SELECT * FROM objetos_salon").fetchone()
            self.assertEqual(
                fila, (7, "Pista existente", "pista", 110, 80, 5.5, 3.75, 0)
            )
            self.assertEqual(
                (fila[5] * PIXELES_POR_METRO, fila[6] * PIXELES_POR_METRO), (220, 150)
            )
            db.execute("UPDATE objetos_salon SET rotacion = 90 WHERE id = 7")
            db.execute(
                """INSERT INTO objetos_salon (nombre,tipo,ancho_m,largo_m)
                          VALUES ('Nuevo', 'barra', 5, 4)"""
            )
        preparar_salon(self.ruta)
        with base(self.ruta) as db:
            self.assertEqual(
                db.execute(
                    "SELECT ancho_m,largo_m,rotacion FROM objetos_salon ORDER BY id"
                ).fetchall(),
                [(5.5, 3.75, 90), (5, 4, 0)],
            )
            self.assertEqual(
                db.execute("SELECT nombre FROM migraciones_salon").fetchall(),
                [(MIGRACION_METROS,)],
            )

    def test_base_nueva(self):
        preparar_salon(self.ruta)
        preparar_salon(self.ruta)
        with base(self.ruta) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM objetos_salon").fetchone()[0], 0
            )

    def test_fallo_revierte_toda_la_migracion(self):
        crear_base_antigua(self.ruta, ancho=-1)
        with self.assertRaises(sqlite3.IntegrityError):
            preparar_salon(self.ruta)
        with base(self.ruta) as db:
            self.assertEqual(
                db.execute("SELECT ancho FROM objetos_salon").fetchone()[0], -1
            )
            self.assertIsNone(
                db.execute(
                    "SELECT name FROM sqlite_master WHERE name='migraciones_salon'"
                ).fetchone()
            )
            self.assertIsNone(
                db.execute(
                    "SELECT name FROM sqlite_master WHERE name='objetos_salon_metros'"
                ).fetchone()
            )


class ApiSalonTests(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        self.ruta = str(Path(self.temporal.name) / "salon.db")
        crear_base_antigua(self.ruta)
        conectar = sqlite3.connect

        def conectar_prueba(ruta, *args, **kwargs):
            return conectar(
                self.ruta if ruta == "wedding.db" else ruta, *args, **kwargs
            )

        parche = patch("main.sqlite3.connect", side_effect=conectar_prueba)
        parche.start()
        self.addCleanup(parche.stop)
        preparar_para_api(self.ruta)
        self.client = TestClient(main.app)
        self.client.__enter__()
        autenticar_cliente(self.client, self.ruta)
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_inicio_publica_escala_de_base_migrada(self):
        self.assertEqual(
            self.client.get("/salon/config").json(), {"pixeles_por_metro": 40}
        )
        objeto = self.client.get("/objetos-salon").json()[0]
        self.assertEqual(
            (objeto["ancho_m"], objeto["largo_m"], objeto["rotacion"]), (5.5, 3.75, 0)
        )

    def test_formulario_y_archivos_servidos_en_metros_sin_cache_antigua(self):
        pagina = self.client.get("/mesas/vista")
        self.assertEqual(pagina.status_code, 200)
        self.assertEqual(pagina.headers["cache-control"], "no-store")
        self.assertIn("Ancho (metros)", pagina.text)
        self.assertIn("Largo (metros)", pagina.text)
        self.assertNotIn("píxeles", pagina.text)
        script_url = re.search(
            r'<script src="([^"]+mesas\.js\?v=[^"]+)"', pagina.text
        ).group(1)
        script = self.client.get(script_url)
        self.assertEqual(script.status_code, 200)
        self.assertEqual(script.headers["cache-control"], "no-store")
        self.assertIn("largo_m:Number($('largo-objeto').value)", script.text)
        css_url = re.search(r'href="([^"]+salon\.css\?v=[^"]+)"', pagina.text).group(1)
        css = self.client.get(css_url)
        self.assertEqual(css.status_code, 200)
        self.assertEqual(css.headers["cache-control"], "no-store")

    def test_crear_girar_mover_y_recargar(self):
        respuesta = self.client.post(
            "/objetos-salon",
            json={"nombre": "Pista 5 × 4", "tipo": "pista", "ancho_m": 5, "largo_m": 4},
        )
        self.assertEqual(respuesta.status_code, 200)
        id_objeto = respuesta.json()["id"]
        for esperado in (90, 180, 270, 0, 90):
            respuesta = self.client.patch(f"/objetos-salon/{id_objeto}/rotacion")
            self.assertEqual(respuesta.json(), {"rotacion": esperado})
        self.assertEqual(
            self.client.patch(
                f"/objetos-salon/{id_objeto}/posicion", json={"x": 230, "y": 140}
            ).status_code,
            200,
        )
        preparar_salon(self.ruta)
        with base(self.ruta) as db:
            self.assertEqual(
                db.execute(
                    "SELECT ancho_m,largo_m,rotacion,x,y FROM objetos_salon WHERE id=?",
                    (id_objeto,),
                ).fetchone(),
                (5, 4, 90, 230, 140),
            )
        objeto = next(
            o for o in self.client.get("/objetos-salon").json() if o["id"] == id_objeto
        )
        self.assertEqual(
            (objeto["ancho_m"], objeto["largo_m"], objeto["rotacion"]), (5, 4, 90)
        )

    def test_rechaza_medidas_invalidas(self):
        for campo in ("ancho_m", "largo_m"):
            for valor in (0, -1, "NaN", "Infinity", "texto"):
                with self.subTest(campo=campo, valor=valor):
                    datos = {
                        "nombre": "Inválido",
                        "tipo": "pista",
                        "ancho_m": 5,
                        "largo_m": 4,
                        campo: valor,
                    }
                    self.assertEqual(
                        self.client.post("/objetos-salon", json=datos).status_code, 422
                    )
                    self.assertEqual(
                        self.client.patch(
                            "/objetos-salon/7/medidas", json=datos
                        ).status_code,
                        422,
                    )
        self.assertEqual(len(self.client.get("/objetos-salon").json()), 1)
        objeto = self.client.get("/objetos-salon").json()[0]
        self.assertEqual((objeto["ancho_m"], objeto["largo_m"]), (5.5, 3.75))

    def test_editar_medidas_conserva_objeto_posicion_y_giro(self):
        self.client.patch("/objetos-salon/7/rotacion")
        respuesta = self.client.patch(
            "/objetos-salon/7/medidas", json={"ancho_m": 6.25, "largo_m": 4.5}
        )
        self.assertEqual(respuesta.status_code, 200)
        preparar_salon(self.ruta)
        objetos = self.client.get("/objetos-salon").json()
        self.assertEqual(
            objetos,
            [
                {
                    "id": 7,
                    "nombre": "Pista existente",
                    "tipo": "pista",
                    "x": 110,
                    "y": 80,
                    "ancho_m": 6.25,
                    "largo_m": 4.5,
                    "rotacion": 90,
                }
            ],
        )
        with base(self.ruta) as db:
            self.assertEqual(
                db.execute(
                    "SELECT ancho_m,largo_m FROM objetos_salon WHERE id=7"
                ).fetchone(),
                (6.25, 4.5),
            )

    def test_giro_inexistente_y_eliminacion(self):
        self.assertEqual(
            self.client.patch("/objetos-salon/999/rotacion").status_code, 404
        )
        self.assertEqual(
            self.client.patch(
                "/objetos-salon/999/medidas", json={"ancho_m": 5, "largo_m": 4}
            ).status_code,
            404,
        )
        self.assertEqual(self.client.delete("/objetos-salon/7").status_code, 200)
        self.assertEqual(self.client.get("/objetos-salon").json(), [])


if __name__ == "__main__":
    unittest.main()
