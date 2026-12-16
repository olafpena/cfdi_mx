"""Pruebas del complemento de pago, sin Frappe ni sitio:

    python -m unittest cfdi_mx.tests.test_pagos20

Con CFDI_XSD=/carpeta (cfdv40.xsd y Pagos20.xsd del SAT con sus schemaLocation locales, unidos
por un todo.xsd) también valida el XML contra los esquemas.
"""

import os
import unittest
from decimal import Decimal

from lxml import etree

from cfdi_mx.comprobante import pagos20, sello, xml40
from cfdi_mx.comprobante.csd_prueba import generar
from cfdi_mx.pac.simulado import PACSimulado
from cfdi_mx.tests.test_comprobante import _factura

NS = {"cfdi": xml40.NS_CFDI, "p": pagos20.NS_PAGO}


class Emisor:
    ambiente = "Pruebas"


def _timbrada(factura=None):
    xml = PACSimulado(Emisor()).timbrar(xml40.a_bytes(xml40.construir(factura or _factura()))).xml
    return pagos20.datos_factura(xml)


def _sencilla(**cambios):
    """Factura de 1,000.00 + IVA."""
    f = _factura()
    f["conceptos"] = [{"clave_prod_serv": "78181501", "cantidad": 1, "clave_unidad": "E48", "descripcion": "Pintura",
                       "valor_unitario": 1000, "objeto_imp": "02",
                       "traslados": [{"impuesto": xml40.IVA, "tipo_factor": "Tasa", "tasa_o_cuota": "0.16"}], **cambios}]
    return f


def _pago(*documentos):
    base = _factura()
    return {"folio": "ACC-PAY-2026-00001", "fecha": "2026-12-16T12:00:00", "lugar_expedicion": "64000",
            "emisor": base["emisor"], "receptor": base["receptor"],
            "pago": {"fecha": "2026-12-16T12:00:00", "forma_pago": "03", "num_operacion": "SPEI 1"},
            "documentos": [{"factura": f, "parcialidad": n, "saldo_anterior": s, "pagado": m}
                           for f, n, s, m in documentos]}


class PruebaPagos(unittest.TestCase):
    def validar(self, raiz):
        if carpeta := os.environ.get("CFDI_XSD"):
            # El esquema pide sello y certificado, que aquí no hay
            copia = etree.fromstring(etree.tostring(raiz))
            for clave, valor in {"Sello": "U0VMTw==", "NoCertificado": "30001000000500003416", "Certificado": "Q0VS"}.items():
                copia.set(clave, valor)
            etree.XMLSchema(etree.parse(f"{carpeta}/todo.xsd")).assertValid(copia)

    def test_pago_total(self):
        raiz = pagos20.construir(_pago((_timbrada(_sencilla()), 1, 1160, 1160)))
        self.validar(raiz)
        self.assertEqual([raiz.get(a) for a in ("TipoDeComprobante", "Moneda", "SubTotal", "Total")], ["P", "XXX", "0", "0"])
        self.assertIsNone(raiz.get("FormaPago"))
        self.assertIsNone(raiz.get("MetodoPago"))
        self.assertEqual(raiz.find("cfdi:Receptor", NS).get("UsoCFDI"), "CP01")
        totales = raiz.find(".//p:Totales", NS)
        self.assertEqual(dict(totales.attrib), {"TotalTrasladosBaseIVA16": "1000.00", "TotalTrasladosImpuestoIVA16": "160.00",
                                                "MontoTotalPagos": "1160.00"})
        self.assertEqual(raiz.find(".//p:DoctoRelacionado", NS).get("ImpSaldoInsoluto"), "0.00")

    def test_parcialidad_prorratea_el_iva(self):
        raiz = pagos20.construir(_pago((_timbrada(_sencilla()), 2, "660.00", "333.33")))
        self.validar(raiz)
        doc = raiz.find(".//p:DoctoRelacionado", NS)
        self.assertEqual([doc.get(a) for a in ("NumParcialidad", "ImpSaldoAnt", "ImpPagado", "ImpSaldoInsoluto")],
                         ["2", "660.00", "333.33", "326.67"])
        t = raiz.find(".//p:TrasladoDR", NS)
        self.assertAlmostEqual(Decimal(t.get("BaseDR")) + Decimal(t.get("ImporteDR")), Decimal("333.33"), places=4)

    def test_varias_facturas_con_retencion_y_sin_impuesto(self):
        mixta, exenta = _timbrada(), _timbrada(_sencilla(objeto_imp="01"))
        raiz = pagos20.construir(_pago((mixta, 1, mixta["total"], mixta["total"]), (exenta, 1, 1000, 400)))
        self.validar(raiz)
        self.assertEqual([x.get("ObjetoImpDR") for x in raiz.findall(".//p:DoctoRelacionado", NS)], ["02", "01"])
        self.assertEqual(raiz.find(".//p:Totales", NS).get("TotalRetencionesISR"), "6.25")
        self.assertEqual(raiz.find(".//p:Pago", NS).get("Monto"), xml40.importe(mixta["total"] + 400))
        suma = sum(Decimal(x.get("BaseDR")) for x in raiz.findall(".//p:TrasladoDR", NS))
        self.assertEqual(Decimal(raiz.find(".//p:TrasladoP", NS).get("BaseP")), suma)

    def test_no_paga_mas_que_el_saldo(self):
        with self.assertRaises(ValueError):
            pagos20.construir(_pago((_timbrada(_sencilla()), 2, 100, 100.01)))

    def test_timbre_en_el_mismo_complemento(self):
        timbre = PACSimulado(Emisor()).timbrar(xml40.a_bytes(pagos20.construir(_pago((_timbrada(_sencilla()), 1, 1160, 1160)))))
        raiz = etree.fromstring(timbre.xml)
        self.assertEqual(len(raiz.findall("cfdi:Complemento", NS)), 1)
        self.assertEqual(len(raiz.find("cfdi:Complemento", NS)), 2)
        self.assertEqual(xml40.timbre_fiscal(timbre.xml)["uuid"], timbre.uuid)

    def test_sello_cubre_el_complemento(self):
        csd = sello.CSD(*generar("EKU9003173C9", "ESCUELA KEMPER URGATE"))
        raiz = sello.sellar_comprobante(pagos20.construir(_pago((_timbrada(_sencilla()), 1, 1160, 500))), csd)
        self.validar(raiz)
        self.assertIn("|500.00|660.00|02|", sello.cadena_original(raiz))
        self.assertTrue(sello.verificar_comprobante(raiz))
        raiz.find(".//p:DoctoRelacionado", NS).set("ImpPagado", "501.00")
        self.assertFalse(sello.verificar_comprobante(raiz))


if __name__ == "__main__":
    unittest.main()
