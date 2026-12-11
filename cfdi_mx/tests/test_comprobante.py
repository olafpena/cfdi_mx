"""Pruebas del XML y del sello, sin Frappe ni sitio:

    python -m unittest cfdi_mx.tests.test_comprobante
"""

import datetime
import unittest
from decimal import Decimal

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from cfdi_mx.comprobante import sello, xml40
from cfdi_mx.pac.simulado import PACSimulado

NO_CERTIFICADO = "30001000000500003416"


def _csd_de_prueba(contrasena="12345678a"):
    """Certificado autofirmado con el número de certificado en ASCII, como los del SAT."""
    llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "EMISOR DE PRUEBA")])
    ahora = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre).public_key(llave.public_key())
            .serial_number(int(NO_CERTIFICADO.encode().hex(), 16))
            .not_valid_before(ahora).not_valid_after(ahora + datetime.timedelta(days=365))
            .sign(llave, hashes.SHA256()))
    cer = cert.public_bytes(serialization.Encoding.DER)
    key = llave.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                              serialization.BestAvailableEncryption(contrasena.encode()))
    return cer, key, contrasena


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

    def test_pac_simulado(self):
        class Emisor:
            ambiente = "Pruebas"

        timbre = PACSimulado(Emisor()).timbrar(xml40.a_bytes(xml40.construir(_factura())))
        self.assertEqual(xml40.timbre_fiscal(timbre.xml)["uuid"], timbre.uuid)

        Emisor.ambiente = "Producción"
        with self.assertRaises(Exception):
            PACSimulado(Emisor()).timbrar(timbre.xml)


class PruebaSello(unittest.TestCase):
    def test_numero_y_sello(self):
        cer, key, contrasena = _csd_de_prueba()
        csd = sello.CSD(cer, key, contrasena)
        self.assertEqual(csd.no_certificado, NO_CERTIFICADO)
        firma = csd.sellar("||4.0|A|1||")
        self.assertTrue(csd.verificar("||4.0|A|1||", firma))
        self.assertFalse(csd.verificar("||4.0|A|2||", firma))

    def test_contrasena_incorrecta(self):
        cer, key, _ = _csd_de_prueba()
        with self.assertRaises(sello.ErrorCSD):
            sello.CSD(cer, key, "otra")

    def test_llave_de_otro_certificado(self):
        cer, _, _ = _csd_de_prueba()
        _, key, contrasena = _csd_de_prueba()
        with self.assertRaises(sello.ErrorCSD):
            sello.CSD(cer, key, contrasena)


if __name__ == "__main__":
    unittest.main()
