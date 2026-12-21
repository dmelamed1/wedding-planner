import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from db_support import preparar_para_api, autenticar_cliente
from presupuesto import preparar_presupuesto


class PresupuestoTests(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = str(Path(temporal.name) / "prueba.db")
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

    def configurar(self, **cambios):
        return self.client.put(
            "/presupuesto/configuracion",
            json={
                "total": "1000000.00",
                "usd_ars": "1500.25",
                "eur_ars": "1700",
                **cambios,
            },
        )

    def gasto(self, **cambios):
        return {
            "nombre": "Seña salón",
            "descripcion": "Incluye mobiliario",
            "proveedor": "El salón",
            "categoria": "salon",
            "importe": "100.25",
            "moneda": "ARS",
            "cargo": "novio",
            "estado": "pendiente",
            "fecha": "2026-12-12",
            **cambios,
        }

    def obtener(self):
        respuesta = self.client.get("/presupuesto")
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()

    def test_inicio_vacio_y_preparacion_repetible(self):
        self.assertEqual(self.obtener()["gastos"], [])
        self.assertEqual(self.obtener()["configuracion"]["total_centavos"], 0)
        self.configurar()
        preparar_presupuesto(self.ruta)
        self.assertEqual(self.obtener()["configuracion"]["total_centavos"], 100000000)

    def test_crear_editar_estado_y_eliminar_persisten(self):
        respuesta = self.client.post("/presupuesto/gastos", json=self.gasto())
        self.assertEqual(respuesta.status_code, 201)
        id_gasto = respuesta.json()["id"]
        gasto = self.obtener()["gastos"][0]
        self.assertEqual(
            (gasto["importe_centavos"], gasto["importe_ars_centavos"]), (10025, 10025)
        )
        self.assertEqual(
            self.client.put(
                f"/presupuesto/gastos/{id_gasto}",
                json=self.gasto(
                    nombre="Saldo salón",
                    importe="1234.56",
                    cargo="compartido",
                    fecha=None,
                ),
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.patch(
                f"/presupuesto/gastos/{id_gasto}/estado", json={"estado": "pagado"}
            ).status_code,
            200,
        )
        preparar_presupuesto(self.ruta)
        gastos = self.obtener()["gastos"]
        self.assertEqual(len(gastos), 1)
        self.assertEqual(
            (
                gastos[0]["id"],
                gastos[0]["importe_centavos"],
                gastos[0]["cargo"],
                gastos[0]["estado"],
            ),
            (id_gasto, 123456, "compartido", "pagado"),
        )
        with closing(sqlite3.connect(self.ruta)) as db:
            self.assertEqual(
                db.execute("SELECT typeof(importe_centavos) FROM gastos").fetchone()[0],
                "integer",
            )
        self.assertEqual(
            self.client.delete(f"/presupuesto/gastos/{id_gasto}").status_code, 200
        )
        self.assertEqual(self.obtener()["gastos"], [])

    def test_conversion_manual_redondeo_y_cambio_de_cotizacion(self):
        self.assertEqual(self.configurar(usd_ars="1.5").status_code, 200)
        self.assertEqual(
            self.client.post(
                "/presupuesto/gastos", json=self.gasto(importe="0.01", moneda="USD")
            ).status_code,
            201,
        )
        self.assertEqual(self.obtener()["gastos"][0]["importe_ars_centavos"], 2)
        self.configurar(usd_ars="1500.25")
        gasto = self.obtener()["gastos"][0]
        self.assertEqual(
            (gasto["importe_centavos"], gasto["importe_ars_centavos"]), (1, 1500)
        )
        self.client.post(
            "/presupuesto/gastos",
            json=self.gasto(importe="10.50", moneda="EUR", cargo="novia"),
        )
        self.assertEqual(self.obtener()["gastos"][0]["importe_ars_centavos"], 1785000)

    def test_exige_cotizacion_sin_asumir_tasa_y_no_permite_quitar_una_usada(self):
        respuesta = self.client.post(
            "/presupuesto/gastos", json=self.gasto(moneda="USD")
        )
        self.assertEqual(respuesta.status_code, 409)
        self.assertIn("tipo de cambio", respuesta.json()["detail"])
        self.assertEqual(self.obtener()["gastos"], [])
        self.configurar()
        self.client.post("/presupuesto/gastos", json=self.gasto(moneda="USD"))
        self.assertEqual(self.configurar(usd_ars=None).status_code, 409)
        self.assertEqual(self.obtener()["configuracion"]["usd_ars"], "1500.25")

    def test_importes_invalidos_no_crean_gastos(self):
        for campo, valores in {
            "importe": ["0", "-1", "0.001", "NaN", "Infinity", "texto"],
            "nombre": ["", "   "],
            "moneda": ["XYZ"],
            "cargo": ["nadie"],
            "estado": ["cancelado"],
            "categoria": ["inexistente"],
            "fecha": ["2026-99-12"],
        }.items():
            for valor in valores:
                with self.subTest(campo=campo, valor=valor):
                    self.assertEqual(
                        self.client.post(
                            "/presupuesto/gastos", json=self.gasto(**{campo: valor})
                        ).status_code,
                        422,
                    )
        self.assertEqual(self.obtener()["gastos"], [])

    def test_configuracion_invalida_y_montos_extremos(self):
        self.configurar()
        for campo, valor in [("total", "-1"), ("usd_ars", "0"), ("eur_ars", "NaN")]:
            self.assertEqual(self.configurar(**{campo: valor}).status_code, 422)
        self.assertEqual(self.obtener()["configuracion"]["total_centavos"], 100000000)
        self.assertEqual(
            self.client.post(
                "/presupuesto/gastos",
                json=self.gasto(importe="90000000000", moneda="USD"),
            ).status_code,
            422,
        )
        self.assertEqual(self.obtener()["gastos"], [])

    def test_error_de_edicion_conserva_el_gasto(self):
        id_gasto = self.client.post("/presupuesto/gastos", json=self.gasto()).json()[
            "id"
        ]
        self.assertEqual(
            self.client.put(
                f"/presupuesto/gastos/{id_gasto}", json=self.gasto(importe="-1")
            ).status_code,
            422,
        )
        self.assertEqual(self.obtener()["gastos"][0]["importe_centavos"], 10025)
        self.assertEqual(
            self.client.put("/presupuesto/gastos/999", json=self.gasto()).status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(
                "/presupuesto/gastos/999/estado", json={"estado": "pagado"}
            ).status_code,
            404,
        )
        self.assertEqual(self.client.delete("/presupuesto/gastos/999").status_code, 404)

    def test_pagina_y_navegacion(self):
        for ruta in ("/", "/mesas/vista", "/presupuesto/vista"):
            pagina = self.client.get(ruta)
            self.assertEqual(pagina.status_code, 200)
            self.assertIn('href="/presupuesto/vista"', pagina.text)
            self.assertEqual(pagina.headers["cache-control"], "no-store")
        for ruta in ("presupuesto.js", "presupuesto-core.js", "presupuesto.css"):
            respuesta = self.client.get("/static/" + ruta + "?v=1")
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
