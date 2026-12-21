"""Timbrado y cancelación de facturas (Sales Invoice) y complementos de pago (Payment Entry).

Las ventas a público en general pueden ir juntas en una Factura Global CFDI (timbrar_global).

    Factura enviada -> timbrar_factura -> Comprobante CFDI (XML timbrado) + uuid en la factura
    Cancelar CFDI   -> cancelar_cfdi   -> el PAC cancela ante el SAT -> ya se puede cancelar
                                          la factura en ERPNext
    Cobro de facturas PPD -> timbrar_pago -> CFDI tipo P con complemento de pagos 2.0
"""

import frappe
from frappe import _
from frappe.utils import get_datetime

from cfdi_mx import pac as pacs
from cfdi_mx.campos import ERROR, SIN_TIMBRAR, TIMBRADO
from cfdi_mx.comprobante import impresion, pagos20, sello, xml40
from cfdi_mx.comprobante.datos import comprobante_de_factura
from cfdi_mx.comprobante.datos_global import comprobante_global
from cfdi_mx.comprobante.datos_pago import (
    VIGENTES, anticipos, complementos_vigentes, comprobante_de_pago, facturas_ppd)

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
    if not pac.requiere_sello and not emisor.certificado:
        return  # PAC Simulado sin CSD: XML sin sello
    sello.sellar_comprobante(comprobante, emisor.csd())


@frappe.whitelist()
def timbrar_factura(factura):
    si = frappe.get_doc("Sales Invoice", factura, for_update=True)
    si.check_permission("submit")
    if si.docstatus != 1:
        frappe.throw(_("Solo se timbran facturas enviadas."))
    if si.factura_global:
        frappe.throw(_("La factura {0} está en la factura global {1}.").format(si.name, si.factura_global))
    return _timbrar(si, "E" if si.is_return else "I", comprobante_de_factura, xml40.construir)


@frappe.whitelist()
def timbrar_pago(pago):
    """Complemento de pago (CFDI tipo P) de un cobro de facturas PPD."""
    pe = frappe.get_doc("Payment Entry", pago, for_update=True)
    pe.check_permission("submit")
    if pe.docstatus != 1:
        frappe.throw(_("Solo se timbran cobros enviados."))
    uuid = _timbrar(pe, "P", comprobante_de_pago, pagos20.construir)
    if previas := anticipos(pe, facturas_ppd(pe)):
        frappe.msgprint(_("El cobro es anterior a la factura {0}. Si fue un anticipo, confirma con tu contador "
                          "que proceda el complemento de pago.").format(", ".join(previas)),
                        title=_("Revisa este complemento"), indicator="orange")
    return uuid


@frappe.whitelist()
def timbrar_global(factura_global):
    doc = frappe.get_doc("Factura Global CFDI", factura_global, for_update=True)
    doc.check_permission("submit")
    if doc.docstatus != 1:
        frappe.throw(_("Solo se timbran facturas globales enviadas."))
    uuid = _timbrar(doc, "I", comprobante_global, xml40.construir)
    doc.marcar_facturas(TIMBRADO, uuid)
    return uuid


@frappe.whitelist()
def cancelar_cfdi_global(factura_global, motivo, uuid_sustitucion=None):
    doc = frappe.get_doc("Factura Global CFDI", factura_global, for_update=True)
    doc.check_permission("cancel")
    # El SAT no cancela un CFDI con notas de crédito vigentes relacionadas
    if notas := frappe.get_all("Sales Invoice", pluck="name", filters={
            "is_return": 1, "docstatus": 1, "estado_cfdi": ["in", VIGENTES],
            "return_against": ["in", [f.factura for f in doc.facturas] or [""]]}):
        frappe.throw(_("La factura global tiene notas de crédito timbradas ({0}). Cancela primero su CFDI.").format(
            ", ".join(notas)))
    estado = _cancelar(doc, motivo, uuid_sustitucion)
    doc.marcar_facturas(estado, doc.uuid_cfdi)
    return estado


@frappe.whitelist()
def pago_requiere_complemento(pago):
    pe = frappe.get_doc("Payment Entry", pago)
    pe.check_permission("read")
    return bool(emisor_activo(pe.company) and facturas_ppd(pe))


@frappe.whitelist()
def descargar_pdf(doctype, name):
    impresion.descargar_pdf(doctype, name)


def _timbrar(doc, tipo, armar, construir):
    """Timbra `doc`: `armar(doc, emisor)` da el diccionario y `construir` lo pasa a XML."""
    if doc.estado_cfdi in VIGENTES:
        frappe.throw(_("{0} ya está timbrado ({1}).").format(doc.name, doc.uuid_cfdi))

    emisor = _requerir_emisor(doc.company)
    pac = pacs.obtener(emisor)
    datos = armar(doc, emisor)
    registro = _comprobante(doc, tipo)
    try:
        comprobante = construir(datos)
        _sellar(comprobante, emisor, pac)
        timbre = pac.timbrar(xml40.a_bytes(comprobante))
    except (pacs.ErrorPAC, sello.ErrorCSD) as e:
        _registrar_error(doc, registro, str(e))
        frappe.throw(str(e), title=_("No se pudo timbrar"))

    registro.update({
        "estado": TIMBRADO, "uuid": timbre.uuid, "fecha_timbrado": get_datetime(timbre.fecha_timbrado),
        "pac": pac.nombre, "rfc_receptor": datos["receptor"]["rfc"], "total": datos["total"], "error": None,
    })
    registro.set("documentos", [{
        "factura": d["nombre"], "uuid_factura": d["factura"]["uuid"], "parcialidad": d["parcialidad"],
        "saldo_anterior": d["saldo_anterior"], "importe_pagado": d["pagado"], "saldo_insoluto": d["saldo_insoluto"],
    } for d in datos.get("documentos", [])])
    registro.save(ignore_permissions=True)
    registro.db_set("xml", _adjuntar(registro, f"{timbre.uuid}.xml", timbre.xml))
    doc.db_set({"estado_cfdi": TIMBRADO, "uuid_cfdi": timbre.uuid, "comprobante_cfdi": registro.name})
    doc.add_comment("Info", _("CFDI timbrado: {0}").format(timbre.uuid))
    return timbre.uuid


@frappe.whitelist()
def cancelar_cfdi(factura, motivo, uuid_sustitucion=None):
    si = frappe.get_doc("Sales Invoice", factura, for_update=True)
    si.check_permission("cancel")
    if si.factura_global:
        frappe.throw(_("La factura {0} se timbró en la factura global {1}: cancela el CFDI desde ahí.").format(
            si.name, si.factura_global))
    if pagos := [p.referencia_name for p in complementos_vigentes(si.name)]:
        frappe.throw(_("La factura tiene complementos de pago vigentes: cancela primero el CFDI de {0}.").format(
            ", ".join(pagos)))
    return _cancelar(si, motivo, uuid_sustitucion)


@frappe.whitelist()
def cancelar_cfdi_pago(pago, motivo, uuid_sustitucion=None):
    pe = frappe.get_doc("Payment Entry", pago, for_update=True)
    pe.check_permission("cancel")
    return _cancelar(pe, motivo, uuid_sustitucion)


def _cancelar(doc, motivo, uuid_sustitucion):
    if doc.estado_cfdi not in VIGENTES:
        frappe.throw(_("{0} no tiene un CFDI vigente.").format(doc.name))
    if motivo not in MOTIVOS:
        frappe.throw(_("Motivo de cancelación inválido: {0}").format(motivo))
    if motivo == "01" and not uuid_sustitucion:
        frappe.throw(_("Con el motivo 01 hace falta el UUID del CFDI que sustituye a este."))

    emisor = _requerir_emisor(doc.company)
    pac = pacs.obtener(emisor)
    registro = frappe.get_doc("Comprobante CFDI", doc.comprobante_cfdi)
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
    doc.db_set("estado_cfdi", resultado.estado)
    doc.add_comment("Info", _("CFDI {0}: {1} (motivo {2})").format(registro.uuid, resultado.estado, motivo))
    return resultado.estado


def timbrar_en_segundo_plano(factura):
    """Para timbrar_al_enviar: el error queda en la factura (estado Error) y en el Comprobante CFDI."""
    try:
        timbrar_factura(factura)
    except frappe.ValidationError:
        frappe.db.rollback()
        frappe.log_error(title=_("CFDI: no se pudo timbrar {0}").format(factura))


def _comprobante(si, tipo):
    """El Comprobante CFDI pendiente del documento (de un intento anterior que falló) o uno nuevo."""
    nombre = frappe.db.get_value("Comprobante CFDI", {
        "referencia_doctype": si.doctype, "referencia_name": si.name, "estado": ["in", [SIN_TIMBRAR, ERROR]]})
    if nombre:
        return frappe.get_doc("Comprobante CFDI", nombre)
    return frappe.get_doc({
        "doctype": "Comprobante CFDI", "tipo": tipo, "company": si.company,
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
