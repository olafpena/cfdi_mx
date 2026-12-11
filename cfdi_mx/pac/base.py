"""Interfaz de los proveedores de certificación (PAC).

Para agregar uno: una subclase de PAC en este paquete, registrada en PACS
(pac/__init__.py), y su nombre en las opciones del campo `pac` del Emisor CFDI.
"""

from dataclasses import dataclass


class ErrorPAC(Exception):
    """Rechazo o falla del PAC; el mensaje se muestra al usuario tal cual."""


@dataclass
class Timbre:
    uuid: str
    fecha_timbrado: str
    xml: bytes  # CFDI completo, con el TimbreFiscalDigital en el Complemento


@dataclass
class Cancelacion:
    # "Cancelado", o "Cancelación en proceso" si el receptor tiene que aceptarla
    estado: str
    acuse: bytes | None = None


class PAC:
    nombre = ""
    # True: el PAC recibe el XML ya sellado con el CSD (lo normal). False: sella él.
    requiere_sello = True

    def __init__(self, emisor):
        """`emisor`: el documento Emisor CFDI (usuario, contraseña, ambiente)."""
        self.emisor = emisor
        self.produccion = emisor.ambiente == "Producción"

    def timbrar(self, xml: bytes) -> Timbre:
        raise NotImplementedError

    def cancelar(self, uuid: str, rfc_emisor: str, rfc_receptor: str, total: str,
                 motivo: str, uuid_sustitucion: str | None = None) -> Cancelacion:
        raise NotImplementedError

    def estado_sat(self, uuid: str, rfc_emisor: str, rfc_receptor: str, total: str) -> str:
        """Estado del CFDI en el SAT: Vigente, Cancelado, No encontrado."""
        raise NotImplementedError
