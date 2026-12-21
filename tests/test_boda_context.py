import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from db_support import preparar_para_api, autenticar_cliente
from migrations.multiusuario_v1 import inventario
from storage import conexion


class ContextoBodaTests(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = str(Path(temporal.name) / "aislamiento.db")
        preparar_para_api(self.ruta)
        entorno = patch.dict(os.environ, {"WEDDING_DB_PATH": self.ruta})
        entorno.start()
        self.addCleanup(entorno.stop)
        with conexion() as db:
            db.execute("INSERT INTO bodas (id,nombre) VALUES (2,'Otra boda')")
            db.execute(
                "INSERT INTO mesas (id,nombre,forma,capacidad,boda_id) VALUES (900,'Privada','redonda',8,2)"
            )
            db.execute(
                "INSERT INTO invitados (id,nombre,apellido,mesa_id,boda_id) VALUES (900,'Privado','Otro',900,2)"
            )
            db.execute(
                "INSERT INTO objetos_salon (id,nombre,tipo,boda_id) VALUES (900,'Privado','pista',2)"
            )
            db.execute(
                "INSERT INTO presupuesto_config (id,total_centavos,boda_id) VALUES (2,9999,2)"
            )
            db.execute(
                "INSERT INTO gastos (id,nombre,categoria,importe_centavos,moneda,cargo,estado,boda_id) VALUES (900,'Privado','otros',100,'USD','novia','pendiente',2)"
            )
            db.execute(
                "INSERT INTO proveedores (id,nombre,categoria,estado,precio_centavos,moneda,boda_id) VALUES (900,'Privado','otros','contratado',1000,'USD',2)"
            )
            db.execute(
                "INSERT INTO pagos_proveedores (id,proveedor_id,importe_centavos,fecha,boda_id) VALUES (900,900,100,'2026-10-18',2)"
            )
            db.execute(
                "INSERT INTO checklist_tareas (id,titulo,responsable,boda_id) VALUES (900,'Privada','ambos',2)"
            )
        self.client = TestClient(main.app)
        self.client.__enter__()
        autenticar_cliente(self.client, self.ruta)
        self.addCleanup(self.client.__exit__, None, None, None)

    def test_lecturas_y_configuracion_solo_boda_actual(self):
        for ruta in [
            "/invitados",
            "/mesas",
            "/objetos-salon",
            "/checklist",
            "/checklist?responsable=novia",
        ]:
            self.assertEqual(self.client.get(ruta).json(), [], ruta)
        self.assertEqual(self.client.get("/proveedores").json()["proveedores"], [])
        presupuesto = self.client.get("/presupuesto").json()
        self.assertEqual(presupuesto["gastos"], [])
        self.assertEqual(presupuesto["configuracion"]["total_centavos"], 0)
        self.assertEqual(
            self.client.put(
                "/presupuesto/configuracion", json={"total": "30"}
            ).status_code,
            200,
        )
        with conexion() as db:
            self.assertEqual(
                [
                    tuple(r)
                    for r in db.execute(
                        "SELECT boda_id,total_centavos FROM presupuesto_config ORDER BY boda_id"
                    )
                ],
                [(1, 3000), (2, 9999)],
            )

    def test_ids_ajenos_no_permiten_mutaciones(self):
        with conexion() as db:
            db.row_factory = None
            antes = inventario(db)
        casos = [
            ("delete", "/invitados/900", None),
            ("patch", "/invitados/900", {"estado": "confirmado"}),
            ("patch", "/invitados/900/datos", {"nombre": "Cambio", "apellido": "Otro"}),
            ("patch", "/invitados/900/mesa", {"mesa_id": None}),
            ("delete", "/mesas/900", None),
            (
                "patch",
                "/mesas/900/datos",
                {"nombre": "Cambio", "forma": "redonda", "capacidad": 8},
            ),
            ("patch", "/mesas/900/posicion", {"x": 1, "y": 1}),
            ("delete", "/objetos-salon/900", None),
            ("patch", "/objetos-salon/900/medidas", {"ancho_m": 1, "largo_m": 1}),
            ("patch", "/objetos-salon/900/rotacion", None),
            ("patch", "/objetos-salon/900/posicion", {"x": 1, "y": 1}),
            ("delete", "/presupuesto/gastos/900", None),
            ("patch", "/presupuesto/gastos/900/estado", {"estado": "pagado"}),
            (
                "put",
                "/presupuesto/gastos/900",
                {"nombre": "Cambio", "categoria": "otros", "importe": "1"},
            ),
            ("delete", "/proveedores/900", None),
            ("put", "/proveedores/900", {"nombre": "Cambio", "categoria": "otros"}),
            ("post", "/proveedores/900/pagos", {"importe": "1", "fecha": "2026-10-18"}),
            ("delete", "/proveedores/900/pagos/900", None),
            ("delete", "/checklist/tareas/900", None),
            ("put", "/checklist/tareas/900", {"titulo": "Cambio"}),
            ("patch", "/checklist/tareas/900/estado", {"completada": True}),
        ]
        for metodo, ruta, datos in casos:
            with self.subTest(metodo=metodo, ruta=ruta):
                self.assertEqual(
                    self.client.request(
                        metodo, ruta, **({"json": datos} if datos else {})
                    ).status_code,
                    404,
                )
        with conexion() as db:
            db.row_factory = None
            self.assertEqual(inventario(db), antes)

    def test_altas_relaciones_y_presupuesto_usando_contexto_del_servidor(self):
        invitado = self.client.post(
            "/invitados", json={"nombre": "Ana", "apellido": "Paz", "boda_id": 2}
        ).json()["invitado"]["id"]
        mesa = self.client.post(
            "/mesas", json={"nombre": "Uno", "forma": "redonda", "capacidad": 8}
        ).json()["mesa"]["id"]
        self.assertEqual(
            self.client.patch(
                f"/invitados/{invitado}/mesa", json={"mesa_id": 900}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(
                f"/invitados/{invitado}/mesa", json={"mesa_id": mesa}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/objetos-salon",
                json={"nombre": "Pista", "tipo": "pista", "ancho_m": 5, "largo_m": 4},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/presupuesto/gastos",
                json={"nombre": "Gasto", "categoria": "otros", "importe": "1"},
            ).status_code,
            201,
        )
        proveedor = self.client.post(
            "/proveedores", json={"nombre": "Foto", "categoria": "foto", "precio": "10"}
        ).json()["id"]
        self.assertEqual(
            self.client.post(
                f"/proveedores/{proveedor}/pagos",
                json={"importe": "3", "fecha": "2026-10-18"},
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post("/checklist/tareas", json={"titulo": "Tarea"}).status_code,
            201,
        )
        gastos = self.client.get("/presupuesto").json()["gastos"]
        self.assertEqual(sum(g["importe_ars_centavos"] for g in gastos), 1100)
        with conexion() as db:
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            for tabla in [
                "invitados",
                "mesas",
                "objetos_salon",
                "gastos",
                "proveedores",
                "pagos_proveedores",
                "checklist_tareas",
            ]:
                self.assertEqual(
                    db.execute(
                        f"SELECT COUNT(*) FROM {tabla} WHERE boda_id=1"
                    ).fetchone()[0],
                    1,
                    tabla,
                )
            with self.assertRaises(sqlite3.IntegrityError) as error:
                db.execute("UPDATE invitados SET mesa_id=900 WHERE id=?", (invitado,))
            self.assertIn("FOREIGN KEY", str(error.exception))

    def test_arranque_no_reescribe_la_base(self):
        antes = Path(self.ruta).read_bytes()
        with TestClient(main.app) as cliente:
            cliente.cookies.update(self.client.cookies)
            self.assertEqual(cliente.get("/invitados").status_code, 200)
        self.assertEqual(Path(self.ruta).read_bytes(), antes)
