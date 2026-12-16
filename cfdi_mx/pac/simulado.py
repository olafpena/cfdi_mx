"""PAC de juguete para desarrollo: agrega un TimbreFiscalDigital con un UUID al azar.

El CFDI que devuelve NO tiene validez fiscal. Se niega a trabajar en ambiente Producción.
"""

import uuid
from datetime import datetime

from lxml import etree

from cfdi_mx.comprobante import sello
from cfdi_mx.pac.base import PAC, Cancelacion, ErrorPAC, Timbre

NS_TFD = "http://www.sat.gob.mx/TimbreFiscalDigital"
NS_CFDI = "http://www.sat.gob.mx/cfd/4"


class PACSimulado(PAC):
    nombre = "Simulado"
    requiere_sello = False  # sella solo si el emisor tiene CSD

    def _revisar_ambiente(self):
        if self.produccion:
            raise ErrorPAC("El PAC Simulado no timbra en ambiente Producción.")

    def timbrar(self, xml: bytes) -> Timbre:
        self._revisar_ambiente()
        raiz = etree.fromstring(xml)
        if raiz.get("Sello") and not sello.verificar_comprobante(raiz):
            raise ErrorPAC("El sello no corresponde al contenido del comprobante.")
        complemento = raiz.find(f"{{{NS_CFDI}}}Complemento")
        if complemento is None:
            complemento = etree.SubElement(raiz, f"{{{NS_CFDI}}}Complemento")
        folio = str(uuid.uuid4()).upper()
        # La hora del comprobante (hora local del emisor), no la del contenedor
        fecha = raiz.get("Fecha") or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        etree.SubElement(complemento, f"{{{NS_TFD}}}TimbreFiscalDigital", nsmap={"tfd": NS_TFD}, attrib={
            "Version": "1.1", "UUID": folio, "FechaTimbrado": fecha, "RfcProvCertif": "AAA010101AAA",
            "SelloCFD": raiz.get("Sello", "SIMULADO"), "NoCertificadoSAT": "00000000000000000000",
            "SelloSAT": "SIMULADO",
        })
        return Timbre(uuid=folio, fecha_timbrado=fecha,
                      xml=etree.tostring(raiz, xml_declaration=True, encoding="UTF-8"))

    def cancelar(self, uuid, rfc_emisor, rfc_receptor, total, motivo, uuid_sustitucion=None):
        self._revisar_ambiente()
        return Cancelacion(estado="Cancelado", acuse=f"Acuse simulado de {uuid}, motivo {motivo}".encode())

    def estado_sat(self, uuid, rfc_emisor, rfc_receptor, total):
        return "Vigente"
