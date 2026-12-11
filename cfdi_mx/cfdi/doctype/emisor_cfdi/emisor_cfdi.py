import frappe
from frappe import _
from frappe.model.document import Document


class EmisorCFDI(Document):
    def validate(self):
        if self.lugar_expedicion and not (len(self.lugar_expedicion) == 5 and self.lugar_expedicion.isdigit()):
            frappe.throw(_("El lugar de expedición es un código postal de 5 dígitos."))
        if self.activo and not self.rfc:
            frappe.throw(_("Captura el RFC (Tax ID) de la compañía {0}.").format(self.company))
        if self.has_value_changed("certificado") or self.has_value_changed("llave"):
            self.leer_certificado()

    def leer_certificado(self):
        """Número y vigencia del .cer, y que la llave abra con su contraseña y sea la del certificado."""
        if not self.certificado:
            self.no_certificado = self.vigencia_desde = self.vigencia_hasta = None
            return
        csd = self.csd(validar_llave=bool(self.llave))
        self.no_certificado = csd.no_certificado
        self.vigencia_desde, self.vigencia_hasta = csd.vigencia_desde, csd.vigencia_hasta

    def csd(self, validar_llave=True):
        from cfdi_mx.comprobante.sello import CSD

        cer = _contenido(self.certificado)
        if not validar_llave:
            return CSD(cer)
        if not self.llave:
            frappe.throw(_("Falta la llave privada (.key) del CSD."))
        return CSD(cer, _contenido(self.llave), self.get_password("contrasena_llave", raise_exception=False) or "")


def _contenido(url):
    return frappe.get_doc("File", {"file_url": url}).get_content()


@frappe.whitelist()
def emisor_de(company):
    """Nombre del Emisor CFDI activo de la compañía, o None."""
    return frappe.db.get_value("Emisor CFDI", {"company": company, "activo": 1})
