import frappe
from frappe import _
from frappe.model.document import Document


class EmisorCFDI(Document):
    def validate(self):
        if self.lugar_expedicion and not (len(self.lugar_expedicion) == 5 and self.lugar_expedicion.isdigit()):
            frappe.throw(_("El lugar de expedición es un código postal de 5 dígitos."))
        if self.activo and not self.rfc:
            frappe.throw(_("Captura el RFC (Tax ID) de la compañía {0}.").format(self.company))
        for campo in ("certificado", "llave"):
            if self.get(campo) and not self.get(campo).startswith("/private/"):
                frappe.throw(_("Sube los archivos del CSD como privados: {0} quedaría a la vista de cualquiera.").format(
                    self.meta.get_label(campo)))
        if any(self.has_value_changed(c) for c in ("certificado", "llave", "contrasena_llave", "rfc", "ambiente")):
            self.leer_certificado()

    def leer_certificado(self):
        """Número y vigencia del .cer, y que la llave abra con su contraseña y sea la del certificado."""
        if not self.certificado:
            self.no_certificado = self.vigencia_desde = self.vigencia_hasta = None
            return
        from cfdi_mx.comprobante.sello import ErrorCSD

        try:
            csd = self.csd(validar_llave=bool(self.llave))
        except ErrorCSD as e:
            frappe.throw(str(e), title=_("Certificado de sello digital"))
        if csd.es_efirma:
            frappe.throw(_("Ese certificado es de una e.firma. Para facturar sube el CSD."))
        if csd.rfc != (self.rfc or "").strip().upper():
            frappe.throw(_("El CSD es del RFC {0} y el emisor es {1}.").format(csd.rfc or _("(sin RFC)"), self.rfc))
        if csd.es_de_prueba and self.ambiente == "Producción":
            frappe.throw(_("El CSD de prueba no sirve en ambiente Producción: sube el que emitió el SAT."))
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
    # Binarios: sin encodings, Frappe los decodifica como texto y los echa a perder
    contenido = frappe.get_doc("File", {"file_url": url}).get_content(encodings=[])
    return contenido.encode("latin-1") if isinstance(contenido, str) else contenido


@frappe.whitelist()
def emisor_de(company):
    """Nombre del Emisor CFDI activo de la compañía, o None."""
    return frappe.db.get_value("Emisor CFDI", {"company": company, "activo": 1})
