"""Certificado de sello digital (CSD), cadena original y sello del CFDI 4.0.

Sin Frappe: se prueba con `python -m unittest cfdi_mx.tests.test_comprobante`.

La cadena original sale de las hojas XSLT del SAT, sin modificar, en xslt/:

    cadenaoriginal_4_0.xslt   https://www.sat.gob.mx/sitio_internet/cfd/4/cadenaoriginal_4_0/cadenaoriginal_4_0.xslt
    utilerias.xslt            https://www.sat.gob.mx/sitio_internet/cfd/2/cadenaoriginal_2_0/utilerias.xslt
    Pagos20.xslt              https://www.sat.gob.mx/sitio_internet/cfd/Pagos/Pagos20.xslt

La principal incluye por URL las de todos los complementos. Nunca se sale a la red: las que no
están en xslt/ se sustituyen por una hoja vacía, y un CFDI que traiga uno de esos complementos no
se sella (la cadena saldría incompleta). Para agregar uno: su .xslt en la carpeta y su namespace
en COMPLEMENTOS.
"""

import base64
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.x509.oid import NameOID
from lxml import etree

CARPETA_XSLT = Path(__file__).parent / "xslt"
XSLT_CADENA = CARPETA_XSLT / "cadenaoriginal_4_0.xslt"
HOJA_VACIA = b'<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform"/>'

NS_CFDI = "http://www.sat.gob.mx/cfd/4"
# El timbre no entra en la cadena del emisor, pero puede venir en un CFDI ya timbrado
COMPLEMENTOS = {"http://www.sat.gob.mx/Pagos20", "http://www.sat.gob.mx/TimbreFiscalDigital"}


class ErrorCSD(Exception):
    pass


class CSD:
    """El .cer y, para sellar, el .key (DER, PKCS#8 cifrado) con su contraseña."""

    def __init__(self, cer: bytes, key: bytes | None = None, contrasena: str = ""):
        try:
            self.certificado = x509.load_der_x509_certificate(cer)
        except ValueError as e:
            raise ErrorCSD("El certificado no es un .cer válido (DER).") from e
        self.llave = None
        if key is not None:
            try:
                self.llave = serialization.load_der_private_key(key, contrasena.encode() or None)
            except (ValueError, TypeError) as e:
                raise ErrorCSD("No se pudo abrir la llave: revisa el archivo .key y su contraseña.") from e
            if self.llave.public_key().public_numbers() != self.certificado.public_key().public_numbers():
                raise ErrorCSD("La llave privada no corresponde al certificado.")

    @property
    def no_certificado(self) -> str:
        """El SAT pone el número (20 dígitos) en ASCII dentro del número de serie."""
        hexadecimal = format(self.certificado.serial_number, "x")
        if len(hexadecimal) % 2:
            hexadecimal = "0" + hexadecimal
        return bytes.fromhex(hexadecimal).decode("ascii", errors="replace")

    def _del_sujeto(self, oid) -> str:
        valores = self.certificado.subject.get_attributes_for_oid(oid)
        return str(valores[0].value).strip() if valores else ""

    @property
    def rfc(self) -> str:
        """RFC del titular: x500UniqueIdentifier trae "RFC" o "RFC / RFC del representante"."""
        return self._del_sujeto(NameOID.X500_UNIQUE_IDENTIFIER).split("/")[0].strip().upper()

    @property
    def es_efirma(self) -> bool:
        """El CSD lleva la sucursal en OU; la e.firma no."""
        return not self._del_sujeto(NameOID.ORGANIZATIONAL_UNIT_NAME)

    @property
    def es_de_prueba(self) -> bool:
        """Autofirmado (csd_prueba.py): no lo emitió el SAT."""
        return self.certificado.issuer == self.certificado.subject

    @property
    def certificado_base64(self) -> str:
        return base64.b64encode(self.certificado.public_bytes(serialization.Encoding.DER)).decode()

    @property
    def vigencia_desde(self):
        return self.certificado.not_valid_before_utc.replace(tzinfo=None)

    @property
    def vigencia_hasta(self):
        return self.certificado.not_valid_after_utc.replace(tzinfo=None)

    def sellar(self, cadena_original: str) -> str:
        """SHA-256 con RSA (PKCS#1 v1.5) de la cadena original en UTF-8, en base64."""
        if self.llave is None:
            raise ErrorCSD("Para sellar hace falta la llave privada del CSD.")
        firma = self.llave.sign(cadena_original.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
        return base64.b64encode(firma).decode()

    def verificar(self, cadena_original: str, sello: str) -> bool:
        try:
            self.certificado.public_key().verify(
                base64.b64decode(sello), cadena_original.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
            return True
        except Exception:
            return False


class _HojasLocales(etree.Resolver):
    """Los xsl:include del SAT, desde xslt/ y sin red."""

    def resolve(self, url, _id, contexto):
        archivo = CARPETA_XSLT / url.rsplit("/", 1)[-1]
        if archivo.exists():
            return self.resolve_string(archivo.read_bytes(), contexto, base_url=url)
        return self.resolve_string(HOJA_VACIA, contexto, base_url=url)


@lru_cache(maxsize=1)
def _transformacion():
    analizador = etree.XMLParser(no_network=True)
    analizador.resolvers.add(_HojasLocales())
    return etree.XSLT(etree.parse(str(XSLT_CADENA), analizador))


def _revisar_complementos(comprobante):
    for nodo in comprobante.iterfind(f".//{{{NS_CFDI}}}Complemento/*"):
        if (ns := etree.QName(nodo).namespace) not in COMPLEMENTOS:
            raise ErrorCSD(f"No se puede sellar el complemento {ns}: falta su hoja XSLT del SAT "
                           "(ver cfdi_mx/comprobante/sello.py).")
    if comprobante.find(f".//{{{NS_CFDI}}}ComplementoConcepto") is not None:
        raise ErrorCSD("No se pueden sellar complementos de concepto: falta su hoja XSLT del SAT.")


def cadena_original(comprobante) -> str:
    """Cadena original del Comprobante (elemento lxml) según la XSLT del SAT."""
    _revisar_complementos(comprobante)
    return str(_transformacion()(comprobante))


def sellar_comprobante(comprobante, csd: CSD):
    """Pone NoCertificado, Certificado y Sello en el Comprobante (elemento lxml)."""
    ahora = datetime.now(timezone.utc).replace(tzinfo=None)
    if not csd.vigencia_desde <= ahora <= csd.vigencia_hasta:
        raise ErrorCSD(f"El CSD {csd.no_certificado} no está vigente: del {csd.vigencia_desde:%d/%m/%Y} "
                       f"al {csd.vigencia_hasta:%d/%m/%Y}.")
    comprobante.set("NoCertificado", csd.no_certificado)
    comprobante.set("Certificado", csd.certificado_base64)
    comprobante.set("Sello", csd.sellar(cadena_original(comprobante)))
    return comprobante


def verificar_comprobante(comprobante) -> bool:
    """El Sello del Comprobante corresponde a su contenido y a su Certificado."""
    csd = CSD(base64.b64decode(comprobante.get("Certificado", "")))
    return comprobante.get("NoCertificado") == csd.no_certificado \
        and csd.verificar(cadena_original(comprobante), comprobante.get("Sello", ""))
