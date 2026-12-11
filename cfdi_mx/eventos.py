"""doc_events de hooks.py. Solo actúan en compañías con un Emisor CFDI activo."""

import frappe
from frappe import _

from cfdi_mx.campos import CANCELACION_EN_PROCESO, PPD, TIMBRADO
from cfdi_mx.comprobante.datos import FORMA_POR_DEFINIR, faltantes


def _emisor(company):
    return frappe.db.get_value("Emisor CFDI", {"company": company, "activo": 1},
                               ["name", "timbrar_al_enviar"], as_dict=True)


def validar_factura(doc, method=None):
    if not _emisor(doc.company):
        return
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
    if emisor and emisor.timbrar_al_enviar:
        frappe.enqueue("cfdi_mx.timbrado.timbrar_en_segundo_plano", factura=doc.name,
                       queue="short", enqueue_after_commit=True)


def antes_de_cancelar_factura(doc, method=None):
    if doc.get("estado_cfdi") in (TIMBRADO, CANCELACION_EN_PROCESO):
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
    # TODO: complemento de pago 2.0 (CFDI tipo P) al enviar el cobro
