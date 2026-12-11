"""Timbrado y cancelación de facturas (Sales Invoice).

    Factura enviada -> timbrar_factura -> Comprobante CFDI (XML timbrado) + uuid en la factura
    Cancelar CFDI   -> cancelar_cfdi   -> el PAC cancela ante el SAT -> ya se puede cancelar
                                          la factura en ERPNext
"""

import frappe
from frappe import _
from frappe.utils import get_datetime

from cfdi_mx import pac as pacs
from cfdi_mx.campos import CANCELACION_EN_PROCESO, CANCELADO, ERROR, SIN_TIMBRAR, TIMBRADO
from cfdi_mx.comprobante import sello, xml40
from cfdi_mx.comprobante.datos import comprobante_de_factura

MOTIVOS = {"01", "02", "03", "04"}


def emisor_activo(company):
    nombre = frappe.db.get_value("Emisor CFDI", {"company": company, "activo": 1})
    return frappe.get_doc("Emisor CFDI", nombre) if nombre else None


def _requerir_emisor(company):
    emisor = emisor_activo(company)
    if not emisor:
        frappe.throw(_("La compañía {0} no tiene un Emisor CFDI activo.").format(company))
    return emisor


def _sellar(comprobante, emisor, pac):
    if not pac.requiere_sello and not (emisor.certificado and sello.xslt_disponible()):
        return  # PAC Simulado sin CSD: XML sin sello
    sello.sellar_comprobante(comprobante, emisor.csd())


@frappe.whitelist()
def timbrar_factura(factura):
    si = frappe.get_doc("Sales Invoice", factura)
    si.check_permission("submit")
    if si.docstatus != 1:
        frappe.throw(_("Solo se timbran facturas enviadas."))
    if si.estado_cfdi in (TIMBRADO, CANCELACION_EN_PROCESO):
        frappe.throw(_("La factura ya está timbrada ({0}).").format(si.uuid_cfdi))

    emisor = _requerir_emisor(si.company)
    pac = pacs.obtener(emisor)
    registro = _comprobante(si)
    try:
        datos = comprobante_de_factura(si, emisor)
        comprobante = xml40.construir(datos)
        _sellar(comprobante, emisor, pac)
        timbre = pac.timbrar(xml40.a_bytes(comprobante))
    except (pacs.ErrorPAC, sello.ErrorCSD) as e:
        _registrar_error(si, registro, str(e))
        frappe.throw(str(e), title=_("No se pudo timbrar"))

    registro.update({
        "estado": TIMBRADO, "uuid": timbre.uuid, "fecha_timbrado": get_datetime(timbre.fecha_timbrado),
        "pac": pac.nombre, "rfc_receptor": datos["receptor"]["rfc"], "total": datos["total"], "error": None,
    })
    registro.save(ignore_permissions=True)
    registro.db_set("xml", _adjuntar(registro, f"{timbre.uuid}.xml", timbre.xml))
    si.db_set({"estado_cfdi": TIMBRADO, "uuid_cfdi": timbre.uuid, "comprobante_cfdi": registro.name})
    si.add_comment("Info", _("CFDI timbrado: {0}").format(timbre.uuid))
    return timbre.uuid


@frappe.whitelist()
def cancelar_cfdi(factura, motivo, uuid_sustitucion=None):
    si = frappe.get_doc("Sales Invoice", factura)
    si.check_permission("cancel")
    if si.estado_cfdi not in (TIMBRADO, CANCELACION_EN_PROCESO):
        frappe.throw(_("La factura no tiene un CFDI vigente."))
    if motivo not in MOTIVOS:
        frappe.throw(_("Motivo de cancelación inválido: {0}").format(motivo))
    if motivo == "01" and not uuid_sustitucion:
        frappe.throw(_("Con el motivo 01 hace falta el UUID del CFDI que sustituye a este."))

    emisor = _requerir_emisor(si.company)
    pac = pacs.obtener(emisor)
    registro = frappe.get_doc("Comprobante CFDI", si.comprobante_cfdi)
    try:
        resultado = pac.cancelar(registro.uuid, emisor.rfc, registro.rfc_receptor, xml40.importe(registro.total),
                                 motivo, uuid_sustitucion if motivo == "01" else None)
    except pacs.ErrorPAC as e:
        registro.db_set("error", str(e))
        frappe.throw(str(e), title=_("No se pudo cancelar el CFDI"))

    registro.update({"estado": resultado.estado, "motivo_cancelacion": motivo,
                     "uuid_sustitucion": uuid_sustitucion, "error": None})
    registro.save(ignore_permissions=True)
    if resultado.acuse:
        registro.db_set("acuse_cancelacion", _adjuntar(registro, f"acuse-{registro.uuid}.xml", resultado.acuse))
    si.db_set("estado_cfdi", resultado.estado)
    si.add_comment("Info", _("CFDI {0}: {1} (motivo {2})").format(registro.uuid, resultado.estado, motivo))
    return resultado.estado


def timbrar_en_segundo_plano(factura):
    """Para timbrar_al_enviar: el error queda en la factura (estado Error) y en el Comprobante CFDI."""
    try:
        timbrar_factura(factura)
    except frappe.ValidationError:
        frappe.db.rollback()
        frappe.log_error(title=_("CFDI: no se pudo timbrar {0}").format(factura))


def _comprobante(si):
    """El Comprobante CFDI pendiente de la factura (de un intento anterior que falló) o uno nuevo."""
    nombre = frappe.db.get_value("Comprobante CFDI", {
        "referencia_doctype": si.doctype, "referencia_name": si.name, "estado": ["in", [SIN_TIMBRAR, ERROR]]})
    if nombre:
        return frappe.get_doc("Comprobante CFDI", nombre)
    return frappe.get_doc({
        "doctype": "Comprobante CFDI", "tipo": "E" if si.is_return else "I", "company": si.company,
        "referencia_doctype": si.doctype, "referencia_name": si.name, "estado": SIN_TIMBRAR,
    }).insert(ignore_permissions=True)


def _registrar_error(si, registro, mensaje):
    registro.db_set({"estado": ERROR, "error": mensaje})
    si.db_set({"estado_cfdi": ERROR, "comprobante_cfdi": registro.name})
    # Que el error quede guardado aunque frappe.throw deshaga la transacción
    frappe.db.commit()  # nosemgrep


def _adjuntar(registro, nombre, contenido: bytes):
    archivo = frappe.get_doc({
        "doctype": "File", "file_name": nombre, "content": contenido, "is_private": 1,
        "attached_to_doctype": registro.doctype, "attached_to_name": registro.name,
    }).insert(ignore_permissions=True)
    return archivo.file_url
