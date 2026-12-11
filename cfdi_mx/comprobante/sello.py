"""Certificado de sello digital (CSD), cadena original y sello del CFDI 4.0.

Sin Frappe: se prueba con `python -m unittest cfdi_mx.tests.test_comprobante`.

La cadena original sale de la hoja XSLT del SAT. Descarga a xslt/ (junto a este archivo):

    cadenaoriginal_4_0.xslt   https://www.sat.gob.mx/sitio_internet/cfd/4/cadenaoriginal_4_0/cadenaoriginal_4_0.xslt
    utilerias.xslt            https://www.sat.gob.mx/sitio_internet/cfd/2/cadenaoriginal_2_0/utilerias.xslt

y cambia en cadenaoriginal_4_0.xslt los xsl:include que apuntan a sat.gob.mx por
"utilerias.xslt" (y agrega los de los complementos que vayas a usar, p. ej. Pagos 2.0).
"""

import base64
from functools import lru_cache
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

CARPETA_XSLT = Path(__file__).parent / "xslt"
XSLT_CADENA = CARPETA_XSLT / "cadenaoriginal_4_0.xslt"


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


def xslt_disponible() -> bool:
    return XSLT_CADENA.exists()


@lru_cache(maxsize=1)
def _transformacion():
    from lxml import etree

    if not xslt_disponible():
        raise ErrorCSD(f"Falta la hoja XSLT del SAT para la cadena original: {XSLT_CADENA} "
                       "(ver cfdi_mx/comprobante/sello.py).")
    return etree.XSLT(etree.parse(str(XSLT_CADENA)))


def cadena_original(comprobante) -> str:
    """Cadena original del Comprobante (elemento lxml) según la XSLT del SAT."""
    return str(_transformacion()(comprobante))


def sellar_comprobante(comprobante, csd: CSD):
    """Pone NoCertificado, Certificado y Sello en el Comprobante (elemento lxml)."""
    comprobante.set("NoCertificado", csd.no_certificado)
    comprobante.set("Certificado", csd.certificado_base64)
    comprobante.set("Sello", csd.sellar(cadena_original(comprobante)))
    return comprobante
