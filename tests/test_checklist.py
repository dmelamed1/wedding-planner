import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from db_support import preparar_para_api, autenticar_cliente
from checklist import preparar_checklist


class ChecklistTests(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = str(Path(temporal.name) / "checklist.db")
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

    def crear(self, titulo="Confirmar catering", responsable="ambos"):
        respuesta = self.client.post(
            "/checklist/tareas", json={"titulo": titulo, "responsable": responsable}
        )
        self.assertEqual(respuesta.status_code, 201)
        return respuesta.json()

    def test_crear_completar_editar_y_persistir(self):
        self.assertEqual(self.client.get("/checklist").json(), [])
        tarea = self.crear(titulo="  Confirmar catering  ")
        self.assertEqual(tarea["titulo"], "Confirmar catering")
        self.assertIs(tarea["completada"], False)
        id_tarea = tarea["id"]
        self.assertEqual(
            self.client.patch(
                f"/checklist/tareas/{id_tarea}/estado", json={"completada": True}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.put(
                f"/checklist/tareas/{id_tarea}",
                json={"titulo": "Catering listo", "responsable": "novia"},
            ).status_code,
            200,
        )
        preparar_checklist(self.ruta)
        self.assertEqual(
            self.client.get("/checklist").json(),
            [
                {
                    "id": id_tarea,
                    "titulo": "Catering listo",
                    "responsable": "novia",
                    "completada": True,
                }
            ],
        )
        self.client.patch(
            f"/checklist/tareas/{id_tarea}/estado", json={"completada": False}
        )
        self.assertIs(self.client.get("/checklist").json()[0]["completada"], False)

    def test_filtros_incluyen_ambos_una_sola_vez(self):
        novio = self.crear("Traje", "novio")
        novia = self.crear("Vestido", "novia")
        ambos = self.crear("Elegir música")
        self.assertEqual(len(self.client.get("/checklist").json()), 3)
        for cargo, personal in [("novio", novio), ("novia", novia)]:
            tareas = self.client.get("/checklist", params={"responsable": cargo}).json()
            self.assertEqual({t["id"] for t in tareas}, {personal["id"], ambos["id"]})
        self.client.patch(
            f"/checklist/tareas/{ambos['id']}/estado", json={"completada": True}
        )
        for cargo in ("novio", "novia"):
            conjunta = next(
                t
                for t in self.client.get(
                    "/checklist", params={"responsable": cargo}
                ).json()
                if t["id"] == ambos["id"]
            )
            self.assertIs(conjunta["completada"], True)

    def test_rechaza_datos_invalidos_y_conserva_datos_tras_error(self):
        tarea = self.crear()
        for datos in [
            {"titulo": ""},
            {"titulo": "   "},
            {"titulo": "x" * 181},
            {"titulo": "Tarea", "responsable": "otro"},
        ]:
            self.assertEqual(
                self.client.post("/checklist/tareas", json=datos).status_code, 422
            )
        self.assertEqual(
            self.client.put(
                f"/checklist/tareas/{tarea['id']}", json={"titulo": ""}
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.patch(
                f"/checklist/tareas/{tarea['id']}/estado", json={"completada": "false"}
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.get("/checklist?responsable=otro").status_code, 422
        )
        self.assertEqual(self.client.get("/checklist").json(), [tarea])

    def test_eliminar_y_errores_404(self):
        tarea = self.crear()
        ruta = f"/checklist/tareas/{tarea['id']}"
        self.assertEqual(self.client.delete(ruta).status_code, 200)
        self.assertEqual(self.client.get("/checklist").json(), [])
        self.assertEqual(self.client.delete(ruta).status_code, 404)
        self.assertEqual(
            self.client.put(ruta, json={"titulo": "Otra"}).status_code, 404
        )
        self.assertEqual(
            self.client.patch(ruta + "/estado", json={"completada": True}).status_code,
            404,
        )

    def test_navegacion_y_archivos(self):
        for ruta in ("/", "/mesas/vista", "/presupuesto/vista", "/checklist/vista"):
            respuesta = self.client.get(ruta)
            self.assertEqual(respuesta.status_code, 200)
            self.assertIn('href="/checklist/vista"', respuesta.text)
        for archivo in ("checklist.js", "checklist.css"):
            respuesta = self.client.get("/static/" + archivo)
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
