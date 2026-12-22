"""doc_events de hooks.py. Solo actúan en compañías con un Emisor CFDI activo."""

import frappe
from frappe import _

from cfdi_mx.campos import PPD, SIN_TIMBRAR
from cfdi_mx.comprobante.datos import (
    FORMA_POR_DEFINIR, USO_DEVOLUCION, es_publico_general, faltantes, global_de_devolucion, uso_publico_general)
from cfdi_mx.comprobante.datos_pago import VIGENTES, facturas_ppd


def _emisor(company):
    return frappe.db.get_value("Emisor CFDI", {"company": company, "activo": 1},
                               ["name", "timbrar_al_enviar"], as_dict=True)


def validar_factura(doc, method=None):
    if not _emisor(doc.company):
        return
    if global_de_devolucion(doc):
        doc.uso_cfdi = USO_DEVOLUCION
    elif doc.customer and es_publico_general(frappe.db.get_value("Customer", doc.customer, "tax_id")):
        doc.uso_cfdi = uso_publico_general(doc.is_return)
    if not doc.uso_cfdi and doc.customer:
        doc.uso_cfdi = frappe.db.get_value("Customer", doc.customer, "uso_cfdi")
    if doc.metodo_pago_sat == PPD:
        doc.forma_pago_sat = FORMA_POR_DEFINIR
    # Al enviar (validate corre con docstatus 1): que no falte nada para timbrar
    if doc.docstatus == 1 and (errores := faltantes(doc)):
        frappe.throw(_("Falta para timbrar:") + "<ul><li>" + "</li><li>".join(errores) + "</li></ul>",
                     title=_("Datos fiscales incompletos"))


def al_enviar_factura(doc, method=None):
    emisor = _emisor(doc.company)
    if emisor and doc.metodo_pago_sat == PPD:
        # Anticipos que se aplicaron a esta factura al enviarla
        for pago in set(frappe.get_all("Payment Entry Reference", filters={
                "reference_doctype": doc.doctype, "reference_name": doc.name, "docstatus": 1}, pluck="parent")):
            marcar_pago(frappe.get_doc("Payment Entry", pago))
    # Público en general: alguien decide si va sola o en la factura global
    if emisor and emisor.timbrar_al_enviar and not es_publico_general(
            frappe.db.get_value("Customer", doc.customer, "tax_id")):
        frappe.enqueue("cfdi_mx.timbrado.timbrar_en_segundo_plano", factura=doc.name,
                       queue="short", enqueue_after_commit=True)


def antes_de_cancelar_factura(doc, method=None):
    if doc.get("factura_global"):
        frappe.throw(_("La factura está en la factura global {0}: cancélala primero, o quítala de ahí.").format(
            doc.factura_global))
    if doc.get("estado_cfdi") in VIGENTES:
        frappe.throw(_("La factura tiene un CFDI vigente ({0}). Cancélalo primero ante el SAT con el "
                       "botón CFDI > Cancelar CFDI.").format(doc.uuid_cfdi))


def validar_pago(doc, method=None):
    """Cobros de facturas PPD: llevan complemento de pago, que pide la forma de pago SAT."""
    if doc.docstatus != 1 or doc.payment_type != "Receive" or not _emisor(doc.company):
        return
    facturas = [r.reference_name for r in doc.references if r.reference_doctype == "Sales Invoice"]
    if facturas and not doc.forma_pago_sat and frappe.db.exists(
            "Sales Invoice", {"name": ["in", facturas], "metodo_pago_sat": PPD}):
        frappe.throw(_("Este cobro es de facturas PPD: captura la forma de pago SAT (va en el "
                       "complemento de pago)."))


def marcar_pago(doc, method=None):
    """Al enviar el cobro, o al aplicarlo después a otra factura: si paga facturas PPD le falta su complemento."""
    if not _emisor(doc.company):
        return
    facturas = facturas_ppd(doc)
    if doc.estado_cfdi in VIGENTES:
        timbrado = {d.factura: d.importe_pagado for d in frappe.get_all(
            "Documento Pagado CFDI", filters={"parent": doc.comprobante_cfdi}, fields=["factura", "importe_pagado"])}
        if timbrado != dict(facturas):
            frappe.msgprint(_("El cobro {0} cambió después de timbrar su complemento de pago. Cancela ese CFDI y "
                              "vuelve a timbrarlo para que coincida.").format(doc.name), indicator="orange")
    elif facturas and not doc.estado_cfdi:
        doc.db_set("estado_cfdi", SIN_TIMBRAR)


def antes_de_cancelar_pago(doc, method=None):
    if doc.get("estado_cfdi") in VIGENTES:
        frappe.throw(_("El cobro tiene un complemento de pago vigente ({0}). Cancélalo primero ante el SAT con el "
                       "botón CFDI > Cancelar CFDI.").format(doc.uuid_cfdi))
