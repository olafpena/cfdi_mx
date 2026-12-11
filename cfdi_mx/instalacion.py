"""Deja el sitio listo para timbrar. Idempotente: after_install y el patch v0_1 lo corren.

    bench --site <sitio> execute cfdi_mx.instalacion.instalar

Después: dar de alta el Emisor CFDI de la compañía (régimen, CP, CSD, PAC y las cuentas
de impuestos), poner la clave SAT a artículos y unidades, y los datos fiscales a los clientes.
"""

import frappe

from cfdi_mx.campos import crear_campos_personalizados
from cfdi_mx.catalogos import cargar_semilla

# Mode of Payment de ERPNext (y los que agrega la app taller) -> c_FormaPago
FORMAS_PAGO = {
    "Cash": "01",
    "Cheque": "02",
    "Bank Draft": "02",
    "Wire Transfer": "03",
    "Credit Card": "04",
    "AMEX": "04",
    "Debit Card": "28",
}
# UOM de ERPNext -> c_ClaveUnidad
UNIDADES = {"Nos": "H87", "Unit": "H87", "Hour": "HUR", "Kg": "KGM", "Litre": "LTR", "Meter": "MTR", "Set": "SET"}


def instalar():
    crear_campos_personalizados()
    cargar_semilla()
    _completar("Mode of Payment", "forma_pago_sat", FORMAS_PAGO)
    _completar("UOM", "clave_unidad_sat", UNIDADES)


def _completar(doctype, campo, valores):
    """Pone la clave SAT a los registros que existen y aún no la tienen."""
    for nombre, clave in valores.items():
        if frappe.db.exists(doctype, nombre) and not frappe.db.get_value(doctype, nombre, campo):
            frappe.db.set_value(doctype, nombre, campo, clave, update_modified=False)
