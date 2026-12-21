"""Pruebas del XML y del sello, sin Frappe ni sitio:

    python -m unittest cfdi_mx.tests.test_comprobante
"""

import datetime
import os
import unittest
from decimal import Decimal

from lxml import etree

from cfdi_mx.comprobante import impresion, sello, xml40
from cfdi_mx.comprobante.csd_prueba import NO_CERTIFICADO, generar
from cfdi_mx.pac.base import ErrorPAC
from cfdi_mx.pac.simulado import PACSimulado


def _factura():
    iva = [{"impuesto": xml40.IVA, "tipo_factor": "Tasa", "tasa_o_cuota": "0.16"}]
    return {
        "serie": "A", "folio": "ACC-SINV-2026-00001", "fecha": "2026-12-10T12:00:00",
        "forma_pago": "03", "metodo_pago": "PUE", "moneda": "MXN", "tipo_comprobante": "I",
        "exportacion": "01", "lugar_expedicion": "64000",
        "emisor": {"rfc": "EKU9003173C9", "nombre": "ESCUELA KEMPER URGATE", "regimen_fiscal": "601"},
        "receptor": {"rfc": "XOJI740919U48", "nombre": "INGRID XODAR JIMENEZ", "domicilio_fiscal": "88965",
                     "regimen_fiscal": "612", "uso_cfdi": "G03"},
        "conceptos": [
            {"clave_prod_serv": "01010101", "cantidad": 2, "clave_unidad": "H87", "unidad": "Pieza",
             "descripcion": "Faro delantero", "valor_unitario": "1234.565", "objeto_imp": "02",
             "traslados": [dict(t) for t in iva]},
            {"clave_prod_serv": "01010101", "cantidad": "1.5", "clave_unidad": "E48", "unidad": "Servicio",
             "descripcion": "Mano de obra", "valor_unitario": "333.33", "objeto_imp": "02",
             "traslados": [dict(t) for t in iva],
             "retenciones": [{"impuesto": xml40.ISR, "tipo_factor": "Tasa", "tasa_o_cuota": "0.0125"}]},
            {"clave_prod_serv": "01010101", "cantidad": 1, "clave_unidad": "ACT", "descripcion": "Deducible",
             "valor_unitario": 500, "objeto_imp": "01", "traslados": [dict(t) for t in iva]},
        ],
    }


def validar(prueba, raiz):
    """Contra los esquemas del SAT, si CFDI_XSD dice dónde están (ver test_pagos20.py)."""
    if carpeta := os.environ.get("CFDI_XSD"):
        # El esquema pide sello y certificado, que aquí no hay
        copia = etree.fromstring(xml40.a_bytes(raiz))
        for clave, valor in {"Sello": "U0VMTw==", "NoCertificado": "30001000000500003416", "Certificado": "Q0VS"}.items():
            copia.set(clave, valor)
        etree.XMLSchema(etree.parse(f"{carpeta}/todo.xsd")).assertValid(copia)


class PruebaXML(unittest.TestCase):
    def test_totales_cuadran_con_los_conceptos(self):
        c = xml40.calcular(_factura())
        importes = [con["importe"] for con in c["conceptos"]]
        self.assertEqual(importes, [Decimal("2469.13"), Decimal("500.00"), Decimal("500.00")])
        # ObjetoImp 01: sin impuestos aunque traiga traslados
        self.assertEqual(c["conceptos"][2]["traslados"], [])
        iva = sum(con["traslados"][0]["importe"] for con in c["conceptos"][:2])
        self.assertEqual(c["total_trasladados"], iva)
        self.assertEqual(c["total_retenidos"], Decimal("6.25"))
        self.assertEqual(c["total"], c["subtotal"] + iva - Decimal("6.25"))

    def test_calcular_es_idempotente(self):
        c = xml40.calcular(_factura())
        total = c["total"]
        self.assertEqual(xml40.calcular(c)["total"], total)

    def test_xml(self):
        raiz = xml40.construir(_factura())
        ns = {"cfdi": xml40.NS_CFDI}
        self.assertEqual(raiz.get("Version"), "4.0")
        self.assertEqual(raiz.get("SubTotal"), "3469.13")
        self.assertIsNone(raiz.get("Descuento"))
        conceptos = raiz.findall("cfdi:Conceptos/cfdi:Concepto", ns)
        self.assertEqual([c.get("Cantidad") for c in conceptos], ["2", "1.5", "1"])
        self.assertIsNone(conceptos[2].find("cfdi:Impuestos", ns))
        traslado = raiz.find("cfdi:Impuestos/cfdi:Traslados/cfdi:Traslado", ns)
        self.assertEqual(traslado.get("TasaOCuota"), "0.160000")
        self.assertEqual(traslado.get("Base"), "2969.13")
        self.assertEqual(raiz.find("cfdi:Impuestos", ns).get("TotalImpuestosRetenidos"), "6.25")
        self.assertTrue(xml40.a_bytes(raiz).startswith(b"<?xml"))

    def test_factura_global(self):
        f = _factura()
        f["informacion_global"] = {"periodicidad": "01", "meses": "12", "anio": 2026}
        f["receptor"] = {"rfc": "XAXX010101000", "nombre": "PUBLICO EN GENERAL", "domicilio_fiscal": "64000",
                         "regimen_fiscal": "616", "uso_cfdi": "S01"}
        f["conceptos"] = [{"clave_prod_serv": "01010101", "no_identificacion": f"V-{n}", "cantidad": 1,
                           "clave_unidad": "ACT", "descripcion": "Venta", "valor_unitario": n, "objeto_imp": "02",
                           "traslados": [{"impuesto": xml40.IVA, "tasa_o_cuota": "0.16"}]} for n in (100, 250)]
        raiz = xml40.construir(f)
        validar(self, raiz)
        self.assertEqual(dict(raiz[0].attrib), {"Periodicidad": "01", "Meses": "12", "Año": "2026"})
        self.assertIn("|01|12|2026|", sello.cadena_original(raiz))
        c = impresion.leer(PACSimulado(Emisor()).timbrar(xml40.a_bytes(raiz)).xml)
        self.assertEqual((c["titulo"], c["periodo"], c["total"]), ("Factura global", "Diaria, diciembre 2026", "406.00"))

    def test_nota_de_credito_de_global(self):
        # Como el ejemplo del apéndice 2 de la guía de llenado del CFDI global
        f = _factura()
        f.update({"tipo_comprobante": "E", "relacionados": {"tipo_relacion": "01", "uuids": ["AAACA0C2-3EA4-4506-ABE3-F05771737E69"]}})
        f["receptor"] = {"rfc": "XAXX010101000", "nombre": "PUBLICO EN GENERAL", "domicilio_fiscal": "64000",
                         "regimen_fiscal": "616", "uso_cfdi": "G02"}
        f["conceptos"] = [{"clave_prod_serv": "84111506", "no_identificacion": "ACC-SINV-2026-00001", "cantidad": 1,
                           "clave_unidad": "ACT", "descripcion": "Devolución, descuento o bonificación",
                           "valor_unitario": "179.99", "objeto_imp": "02",
                           "traslados": [{"impuesto": xml40.IVA, "tasa_o_cuota": "0.16"}]}]
        raiz = xml40.construir(f)
        validar(self, raiz)
        ns = {"cfdi": xml40.NS_CFDI}
        self.assertIsNone(raiz.find("cfdi:InformacionGlobal", ns))
        self.assertEqual(raiz.find("cfdi:CfdiRelacionados", ns).get("TipoRelacion"), "01")
        self.assertEqual(raiz.get("Total"), "208.79")
        c = impresion.leer(PACSimulado(Emisor()).timbrar(xml40.a_bytes(raiz)).xml)
        self.assertIsNone(c["periodo"])
        self.assertEqual(c["titulo"], "Nota de crédito")

    def test_pac_simulado(self):
        class Emisor:
            ambiente = "Pruebas"

        timbre = PACSimulado(Emisor()).timbrar(xml40.a_bytes(xml40.construir(_factura())))
        self.assertEqual(xml40.timbre_fiscal(timbre.xml)["uuid"], timbre.uuid)

        Emisor.ambiente = "Producción"
        with self.assertRaises(Exception):
            PACSimulado(Emisor()).timbrar(timbre.xml)


class Emisor:
    ambiente = "Pruebas"


class PruebaSello(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cer, cls.key, cls.contrasena = generar("EKU9003173C9", "ESCUELA KEMPER URGATE")
        cls.csd = sello.CSD(cls.cer, cls.key, cls.contrasena)

    def test_numero_y_sello(self):
        self.assertEqual(self.csd.no_certificado, NO_CERTIFICADO)
        firma = self.csd.sellar("||4.0|A|1||")
        self.assertTrue(self.csd.verificar("||4.0|A|1||", firma))
        self.assertFalse(self.csd.verificar("||4.0|A|2||", firma))

    def test_titular(self):
        self.assertEqual(self.csd.rfc, "EKU9003173C9")
        self.assertTrue(self.csd.es_de_prueba)
        self.assertFalse(self.csd.es_efirma)
        self.assertTrue(sello.CSD(generar("EKU9003173C9", "X", sucursal=None)[0]).es_efirma)

    def test_contrasena_incorrecta(self):
        with self.assertRaises(sello.ErrorCSD):
            sello.CSD(self.cer, self.key, "otra")

    def test_llave_de_otro_certificado(self):
        with self.assertRaises(sello.ErrorCSD):
            sello.CSD(generar("EKU9003173C9", "X")[0], self.key, self.contrasena)

    def test_cadena_original_de_la_factura(self):
        raiz = xml40.construir(_factura())
        raiz.set("NoCertificado", NO_CERTIFICADO)
        cadena = sello.cadena_original(raiz)
        self.assertTrue(cadena.startswith(f"||4.0|A|ACC-SINV-2026-00001|2026-12-10T12:00:00|03|{NO_CERTIFICADO}|3469.13|MXN|"))
        self.assertTrue(cadena.endswith("|2969.13|002|Tasa|0.160000|475.06|475.06||"), cadena)
        self.assertNotIn("\n", cadena)

    def test_sellar_y_verificar_factura(self):
        raiz = sello.sellar_comprobante(xml40.construir(_factura()), self.csd)
        timbre = PACSimulado(Emisor()).timbrar(xml40.a_bytes(raiz))
        self.assertTrue(sello.verificar_comprobante(etree.fromstring(timbre.xml)))
        raiz.set("Total", "1.00")
        self.assertFalse(sello.verificar_comprobante(raiz))
        with self.assertRaises(ErrorPAC):
            PACSimulado(Emisor()).timbrar(xml40.a_bytes(raiz))

    def test_csd_vencido(self):
        ayer = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=30)
        vencido = sello.CSD(*generar("EKU9003173C9", "X", dias=10, desde=ayer))
        with self.assertRaisesRegex(sello.ErrorCSD, "no está vigente"):
            sello.sellar_comprobante(xml40.construir(_factura()), vencido)

    def test_no_sella_complementos_sin_hoja(self):
        raiz = xml40.construir(_factura())
        complemento = etree.SubElement(raiz, f"{{{xml40.NS_CFDI}}}Complemento")
        etree.SubElement(complemento, "{http://www.sat.gob.mx/nomina12}Nomina")
        with self.assertRaisesRegex(sello.ErrorCSD, "nomina12"):
            sello.sellar_comprobante(raiz, self.csd)


if __name__ == "__main__":
    unittest.main()
