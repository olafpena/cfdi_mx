"""Campos fiscales que la app agrega a los DocTypes de ERPNext.

El RFC es el `tax_id` que ya traen Customer, Company y Sales Invoice. Lo del emisor
(régimen, código postal, certificado, PAC) está en el DocType Emisor CFDI, no en Company.
"""

import frappe

# Estados del CFDI en la factura (y en el Comprobante CFDI)
SIN_TIMBRAR = "Sin timbrar"
TIMBRADO = "Timbrado"
CANCELACION_EN_PROCESO = "Cancelación en proceso"
CANCELADO = "Cancelado"
ERROR = "Error"
ESTADOS_CFDI = [SIN_TIMBRAR, TIMBRADO, CANCELACION_EN_PROCESO, CANCELADO, ERROR]

PUE, PPD = "PUE", "PPD"
OBJETO_IMPUESTO = ["01", "02", "03", "04"]
EXPORTACION = ["01", "02", "03", "04"]

CAMPOS_PERSONALIZADOS = {
    "Customer": [
        {"fieldname": "nombre_fiscal", "label": "Nombre fiscal", "fieldtype": "Data",
         "insert_after": "tax_id",
         "description": "Como aparece en la constancia de situación fiscal, sin el régimen societario "
                        "(sin \"S.A. de C.V.\"). Vacío: el nombre del cliente."},
        {"fieldname": "regimen_fiscal", "label": "Régimen fiscal", "fieldtype": "Link",
         "options": "Regimen Fiscal SAT", "insert_after": "nombre_fiscal"},
        {"fieldname": "codigo_postal_fiscal", "label": "Código postal fiscal", "fieldtype": "Data",
         "length": 5, "insert_after": "regimen_fiscal"},
        {"fieldname": "uso_cfdi", "label": "Uso CFDI predeterminado", "fieldtype": "Link",
         "options": "Uso CFDI SAT", "insert_after": "codigo_postal_fiscal"},
    ],
    "Item": [
        {"fieldname": "seccion_sat", "label": "SAT", "fieldtype": "Section Break",
         "insert_after": "item_tax_section_break"},
        {"fieldname": "clave_producto_sat", "label": "Clave producto o servicio SAT", "fieldtype": "Link",
         "options": "Clave Producto SAT", "insert_after": "seccion_sat"},
        {"fieldname": "objeto_impuesto", "label": "Objeto de impuesto", "fieldtype": "Select",
         "options": "\n".join(OBJETO_IMPUESTO), "default": "02", "insert_after": "clave_producto_sat",
         "description": "01 No objeto de impuesto, 02 Sí objeto de impuesto, 03 Sí objeto y no obligado "
                        "al desglose, 04 Sí objeto y no causa impuesto."},
    ],
    "UOM": [
        {"fieldname": "clave_unidad_sat", "label": "Clave unidad SAT", "fieldtype": "Link",
         "options": "Clave Unidad SAT", "insert_after": "must_be_whole_number"},
    ],
    "Mode of Payment": [
        {"fieldname": "forma_pago_sat", "label": "Forma de pago SAT", "fieldtype": "Link",
         "options": "Forma Pago SAT", "insert_after": "type", "in_list_view": 1},
    ],
    "Payment Entry": [
        {"fieldname": "forma_pago_sat", "label": "Forma de pago SAT", "fieldtype": "Link",
         "options": "Forma Pago SAT", "insert_after": "mode_of_payment",
         "fetch_from": "mode_of_payment.forma_pago_sat", "fetch_if_empty": 1},
        {"fieldname": "seccion_cfdi", "label": "CFDI (complemento de pago)", "fieldtype": "Section Break",
         "insert_after": "remarks", "depends_on": "eval:doc.estado_cfdi"},
        {"fieldname": "estado_cfdi", "label": "Estado CFDI", "fieldtype": "Select",
         "options": "\n".join(["", *ESTADOS_CFDI]), "insert_after": "seccion_cfdi", "read_only": 1,
         "allow_on_submit": 1, "no_copy": 1, "in_standard_filter": 1,
         "description": "Vacío: el cobro no paga facturas PPD y no lleva complemento."},
        {"fieldname": "columna_cfdi", "fieldtype": "Column Break", "insert_after": "estado_cfdi"},
        {"fieldname": "uuid_cfdi", "label": "Folio fiscal (UUID)", "fieldtype": "Data",
         "insert_after": "columna_cfdi", "read_only": 1, "allow_on_submit": 1, "no_copy": 1, "search_index": 1},
        {"fieldname": "comprobante_cfdi", "label": "Comprobante CFDI", "fieldtype": "Link",
         "options": "Comprobante CFDI", "insert_after": "uuid_cfdi", "read_only": 1,
         "allow_on_submit": 1, "no_copy": 1},
    ],
    "Sales Invoice": [
        {"fieldname": "cfdi_tab", "label": "CFDI", "fieldtype": "Tab Break", "insert_after": "is_discounted"},
        {"fieldname": "uso_cfdi", "label": "Uso CFDI", "fieldtype": "Link", "options": "Uso CFDI SAT",
         "insert_after": "cfdi_tab", "fetch_from": "customer.uso_cfdi", "fetch_if_empty": 1},
        {"fieldname": "metodo_pago_sat", "label": "Método de pago", "fieldtype": "Select",
         "options": f"{PUE}\n{PPD}", "default": PUE, "insert_after": "uso_cfdi",
         "description": "PUE: pagada al emitirla. PPD: a crédito o en parcialidades; cada cobro "
                        "lleva su complemento de pago."},
        {"fieldname": "forma_pago_sat", "label": "Forma de pago", "fieldtype": "Link",
         "options": "Forma Pago SAT", "insert_after": "metodo_pago_sat",
         "description": "Con PPD siempre es 99 (Por definir)."},
        {"fieldname": "exportacion", "label": "Exportación", "fieldtype": "Select",
         "options": "\n".join(EXPORTACION), "default": "01", "insert_after": "forma_pago_sat",
         "description": "01 No aplica."},
        {"fieldname": "columna_cfdi", "fieldtype": "Column Break", "insert_after": "exportacion"},
        {"fieldname": "estado_cfdi", "label": "Estado CFDI", "fieldtype": "Select",
         "options": "\n".join(ESTADOS_CFDI), "default": SIN_TIMBRAR, "insert_after": "columna_cfdi",
         "read_only": 1, "allow_on_submit": 1, "no_copy": 1, "in_standard_filter": 1},
        {"fieldname": "uuid_cfdi", "label": "Folio fiscal (UUID)", "fieldtype": "Data",
         "insert_after": "estado_cfdi", "read_only": 1, "allow_on_submit": 1, "no_copy": 1,
         "search_index": 1},
        {"fieldname": "comprobante_cfdi", "label": "Comprobante CFDI", "fieldtype": "Link",
         "options": "Comprobante CFDI", "insert_after": "uuid_cfdi", "read_only": 1,
         "allow_on_submit": 1, "no_copy": 1},
        {"fieldname": "factura_global", "label": "Factura global", "fieldtype": "Link",
         "options": "Factura Global CFDI", "insert_after": "comprobante_cfdi", "read_only": 1,
         "allow_on_submit": 1, "no_copy": 1, "depends_on": "eval:doc.factura_global"},
    ],
}


def crear_campos_personalizados():
    from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

    create_custom_fields(CAMPOS_PERSONALIZADOS, update=True)
    frappe.clear_cache()
