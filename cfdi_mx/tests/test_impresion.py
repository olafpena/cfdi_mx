"""Pruebas de la representación impresa, sin Frappe ni sitio:

    python -m unittest cfdi_mx.tests.test_impresion
"""

import unittest
from urllib.parse import parse_qs, urlsplit

from cfdi_mx.comprobante import impresion, pagos20, sello, xml40
from cfdi_mx.comprobante.csd_prueba import generar
from cfdi_mx.pac.simulado import PACSimulado
from cfdi_mx.tests.test_comprobante import Emisor, _factura
from cfdi_mx.tests.test_pagos20 import _pago, _sencilla, _timbrada


def _timbrar(raiz):
    return PACSimulado(Emisor()).timbrar(xml40.a_bytes(raiz)).xml


class PruebaImpresion(unittest.TestCase):
    def test_factura(self):
        raiz = sello.sellar_comprobante(xml40.construir(_factura()), sello.CSD(*generar("EKU9003173C9", "X")))
        c = impresion.leer(_timbrar(raiz))
        self.assertEqual((c["titulo"], c["folio"], c["subtotal"], c["total"]), ("Factura", "ACC-SINV-2026-00001", "3,469.13", "3,937.94"))
        self.assertEqual(c["traslados"], [{"nombre": "IVA", "tasa": "16%", "importe": "475.06"}])
        self.assertEqual(c["retenciones"], [{"nombre": "ISR", "tasa": "", "importe": "6.25"}])
        self.assertEqual([i["tasa"] for i in c["conceptos"][1]["impuestos"]], ["16%", "1.25%"])
        self.assertEqual(c["letra"], "TRES MIL NOVECIENTOS TREINTA Y SIETE PESOS 94/100 M.N.")
        self.assertTrue(c["simulado"])
        self.assertEqual(c["cadena"], f"||1.1|{c['uuid']}|2026-12-10T12:00:00|AAA010101AAA|{c['sello']}|00000000000000000000||")

        q = parse_qs(urlsplit(c["url"].replace("+", "%2B")).query)
        self.assertEqual({k: v[0] for k, v in q.items()}, {"id": c["uuid"], "re": "EKU9003173C9", "rr": "XOJI740919U48",
                                                          "tt": "3937.94", "fe": raiz.get("Sello")[-8:]})

    def test_rfc_con_ampersand(self):
        self.assertIn("re=A%26B010101AAA&", impresion.url_verificacion("U", "A&B010101AAA", "X", "1.00", "x" * 20))

    def test_complemento_de_pago(self):
        c = impresion.leer(_timbrar(pagos20.construir(_pago((_timbrada(_sencilla()), 2, 660, 500)))))
        self.assertEqual((c["titulo"], c["total"], c["letra"]), ("Complemento de pago", "0.00", "QUINIENTOS PESOS 00/100 M.N."))
        pago = c["pagos"][0]
        self.assertEqual((pago["monto"], pago["traslados"][0]["importe"]), ("500.00", "68.97"))
        d = pago["documentos"][0]
        self.assertEqual((d["folio"], d["parcialidad"], d["saldo_insoluto"]), ("A ACC-SINV-2026-00001", "2", "160.00"))

    def test_sin_timbre(self):
        with self.assertRaises(ValueError):
            impresion.leer(xml40.a_bytes(xml40.construir(_factura())))

    def test_en_letra(self):
        for total, letra in {
            "0.50": "CERO PESOS 50/100 M.N.", "1": "UN PESO 00/100 M.N.", "21.05": "VEINTIÚN PESOS 05/100 M.N.",
            "1276": "MIL DOSCIENTOS SETENTA Y SEIS PESOS 00/100 M.N.", "21031": "VEINTIÚN MIL TREINTA Y UN PESOS 00/100 M.N.",
            "31000": "TREINTA Y UN MIL PESOS 00/100 M.N.", "1000000": "UN MILLÓN DE PESOS 00/100 M.N.",
            "2500000.99": "DOS MILLONES QUINIENTOS MIL PESOS 99/100 M.N.",
        }.items():
            self.assertEqual(impresion.en_letra(total), letra)
        self.assertEqual(impresion.en_letra(10, "USD"), "DIEZ 00/100 USD")


if __name__ == "__main__":
    unittest.main()
