import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
from db_support import preparar_para_api, autenticar_cliente
from proveedores import preparar_proveedores


class ProveedoresTests(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = str(Path(temporal.name) / "proveedores.db")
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

    def datos(self, **cambios):
        return {
            "nombre": "Salón Las Rosas",
            "categoria": "salon",
            "precio": "1000.00",
            "moneda": "ARS",
            "cargo": "compartido",
            "estado": "contratado",
            "contacto": "Ana",
            "telefono": "123456",
            "email": "ana@example.com",
            **cambios,
        }

    def crear(self, **cambios):
        respuesta = self.client.post("/proveedores", json=self.datos(**cambios))
        self.assertEqual(respuesta.status_code, 201, respuesta.text)
        return respuesta.json()["id"]

    def pago(self, id, importe):
        return self.client.post(
            f"/proveedores/{id}/pagos",
            json={
                "importe": importe,
                "fecha": "2026-10-18",
                "medio": "Transferencia",
                "nota": "Seña",
            },
        )

    def obtener(self, id):
        return next(
            p
            for p in self.client.get("/proveedores").json()["proveedores"]
            if p["id"] == id
        )

    def gastos(self):
        respuesta = self.client.get("/presupuesto")
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()["gastos"]

    def configurar(self, tasa):
        return self.client.put(
            "/presupuesto/configuracion", json={"total": "1000000", "usd_ars": tasa}
        )

    def test_pagos_parciales_y_saldo_no_duplican_presupuesto(self):
        id = self.crear()
        self.assertEqual(sum(g["importe_centavos"] for g in self.gastos()), 100000)
        pago1 = self.pago(id, "300.25")
        self.assertEqual(pago1.status_code, 201)
        p = self.obtener(id)
        self.assertEqual(
            (p["pagado_centavos"], p["saldo_centavos"], p["estado_pago"]),
            (30025, 69975, "parcial"),
        )
        gastos = self.gastos()
        self.assertEqual(
            {g["estado"]: g["importe_centavos"] for g in gastos},
            {"pagado": 30025, "pendiente": 69975},
        )
        self.assertTrue(all(g["proveedor_id"] == id for g in gastos))
        self.assertEqual(self.pago(id, "699.75").status_code, 201)
        self.assertEqual(self.obtener(id)["estado_pago"], "pagado")
        self.assertEqual(
            [(g["estado"], g["importe_centavos"]) for g in self.gastos()],
            [("pagado", 100000)],
        )
        self.assertEqual(
            self.client.delete(
                f"/proveedores/{id}/pagos/{pago1.json()['id']}"
            ).status_code,
            200,
        )
        self.assertEqual(self.obtener(id)["saldo_centavos"], 30025)
        self.assertEqual(sum(g["importe_centavos"] for g in self.gastos()), 100000)
        preparar_proveedores(self.ruta)
        self.assertEqual(len(self.obtener(id)["pagos"]), 1)
        with closing(sqlite3.connect(self.ruta)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM gastos").fetchone()[0], 0)

    def test_cotizacion_no_cuenta_y_primer_pago_contrata(self):
        id = self.crear(estado="cotizado")
        self.assertEqual(self.gastos(), [])
        self.assertEqual(self.pago(id, "100").status_code, 201)
        self.assertEqual(self.obtener(id)["estado"], "contratado")
        self.assertEqual(sum(g["importe_centavos"] for g in self.gastos()), 100000)
        self.assertEqual(
            self.client.put(
                f"/proveedores/{id}", json=self.datos(estado="descartado")
            ).status_code,
            200,
        )
        self.assertEqual(
            [(g["estado"], g["importe_centavos"]) for g in self.gastos()],
            [("pagado", 10000)],
        )
        self.assertEqual(self.pago(id, "100").status_code, 409)

    def test_edicion_actualiza_presupuesto_y_no_pierde_pagos(self):
        id = self.crear()
        self.pago(id, "300")
        datos = self.datos(
            nombre="Salón nuevo nombre",
            precio="1200",
            categoria="catering",
            cargo="novia",
        )
        self.assertEqual(
            self.client.put(f"/proveedores/{id}", json=datos).status_code, 200
        )
        gastos = self.gastos()
        self.assertEqual(sum(g["importe_centavos"] for g in gastos), 120000)
        self.assertTrue(
            all(g["cargo"] == "novia" and g["categoria"] == "catering" for g in gastos)
        )
        self.assertEqual(len(self.obtener(id)["pagos"]), 1)
        self.assertEqual(
            self.client.put(
                f"/proveedores/{id}", json={**datos, "precio": "200"}
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"/proveedores/{id}", json={**datos, "moneda": "USD"}
            ).status_code,
            409,
        )
        self.assertEqual(self.obtener(id)["precio_centavos"], 120000)

    def test_sobrepago_y_validacion_no_dejan_cambios_parciales(self):
        id = self.crear()
        self.pago(id, "900")
        self.assertEqual(self.pago(id, "100.01").status_code, 409)
        self.assertEqual(self.pago(id, "0").status_code, 422)
        self.assertEqual(self.pago(id, "NaN").status_code, 422)
        self.assertEqual(self.pago(id, "1.001").status_code, 422)
        p = self.obtener(id)
        self.assertEqual((len(p["pagos"]), p["pagado_centavos"]), (1, 90000))
        for campo, valor in [
            ("nombre", "  "),
            ("precio", "-1"),
            ("email", "no-es-email"),
            ("moneda", "XYZ"),
            ("estado", "otro"),
        ]:
            self.assertEqual(
                self.client.post(
                    "/proveedores", json=self.datos(**{campo: valor})
                ).status_code,
                422,
            )

    def test_fx_requerido_y_redondeo_preserva_total_y_reparto(self):
        id = self.crear(estado="cotizado", moneda="USD", precio="0.02")
        self.assertEqual(self.pago(id, "0.01").status_code, 409)
        self.assertEqual(self.obtener(id)["pagos"], [])
        self.assertEqual(self.obtener(id)["estado"], "cotizado")
        self.assertEqual(self.configurar("1.5").status_code, 200)
        self.assertEqual(self.pago(id, "0.01").status_code, 201)
        gastos = self.gastos()
        self.assertEqual(sum(g["importe_ars_centavos"] for g in gastos), 3)
        self.assertEqual(
            {g["estado"]: g["importe_ars_centavos"] for g in gastos},
            {"pagado": 2, "pendiente": 1},
        )
        self.assertEqual(self.configurar(None).status_code, 409)
        self.configurar("2")
        gastos = self.gastos()
        self.assertEqual(sum(g["importe_ars_centavos"] for g in gastos), 4)
        self.assertEqual(sum(g["parte_novio_centavos"] for g in gastos), 2)
        self.assertEqual(sum(g["parte_novia_centavos"] for g in gastos), 2)

    def test_limite_global_incluye_proveedores_y_revierte_mutaciones(self):
        self.client.post(
            "/presupuesto/gastos",
            json={"nombre": "Reserva", "categoria": "otros", "importe": "1"},
        )
        respuesta = self.client.post(
            "/proveedores", json=self.datos(precio="90000000000")
        )
        self.assertEqual(respuesta.status_code, 422)
        self.assertEqual(self.client.get("/proveedores").json()["proveedores"], [])
        id = self.crear(precio="89999999999")
        self.assertEqual(
            self.client.post(
                "/presupuesto/gastos",
                json={"nombre": "Exceso", "categoria": "otros", "importe": "1"},
            ).status_code,
            422,
        )
        self.assertEqual(len(self.gastos()), 2)
        self.assertEqual(self.obtener(id)["saldo_centavos"], 8999999999900)

    def test_borrar_proveedor_no_afecta_gastos_manuales(self):
        self.client.post(
            "/presupuesto/gastos",
            json={"nombre": "Otro gasto", "categoria": "otros", "importe": "50"},
        )
        id = self.crear()
        pago = self.pago(id, "300").json()["id"]
        otro = self.crear(estado="contactado")
        self.assertEqual(
            self.client.delete(f"/proveedores/{otro}/pagos/{pago}").status_code, 404
        )
        self.assertEqual(len(self.obtener(id)["pagos"]), 1)
        self.assertEqual(self.client.delete(f"/proveedores/{id}").status_code, 200)
        self.assertEqual([g["nombre"] for g in self.gastos()], ["Otro gasto"])
        self.assertEqual(self.client.delete(f"/proveedores/{id}").status_code, 404)
        self.assertEqual(self.pago(id, "1").status_code, 404)
        with closing(sqlite3.connect(self.ruta)) as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM pagos_proveedores").fetchone()[0], 0
            )

    def test_navegacion_y_archivos(self):
        for ruta in (
            "/",
            "/mesas/vista",
            "/presupuesto/vista",
            "/checklist/vista",
            "/proveedores/vista",
        ):
            respuesta = self.client.get(ruta)
            self.assertEqual(respuesta.status_code, 200)
            self.assertIn('href="/proveedores/vista"', respuesta.text)
        for archivo in ("proveedores.js", "proveedores-core.js", "proveedores.css"):
            respuesta = self.client.get("/static/" + archivo)
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(respuesta.headers["cache-control"], "no-store")


if __name__ == "__main__":
    unittest.main()
