"""Campos del complemento de pago en Payment Entry y estado de los cobros de facturas PPD que ya existen."""

import frappe

from cfdi_mx.campos import PPD, crear_campos_personalizados
from cfdi_mx.eventos import marcar_pago


def execute():
    crear_campos_personalizados()
    facturas = frappe.get_all("Sales Invoice", filters={"metodo_pago_sat": PPD, "docstatus": 1}, pluck="name")
    for pago in set(frappe.get_all("Payment Entry Reference", filters={
            "reference_doctype": "Sales Invoice", "reference_name": ["in", facturas or ["-"]], "docstatus": 1},
            pluck="parent")):
        marcar_pago(frappe.get_doc("Payment Entry", pago))
