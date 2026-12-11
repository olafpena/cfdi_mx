app_name = "cfdi_mx"
app_title = "CFDI México"
app_publisher = "Ariel Peña"
app_description = "Facturación electrónica CFDI 4.0 (México) para ERPNext"
app_email = "olafpena@gmail.com"
app_license = "MIT"
required_apps = ["erpnext"]

# Campos fiscales, catálogos SAT básicos y la forma de pago SAT de cada Mode of Payment
# (cfdi_mx/instalacion.py). Es idempotente: también lo corre el patch v0_1.
after_install = "cfdi_mx.instalacion.instalar"

# Botones Timbrar / Cancelar CFDI / XML en la factura (public/js/sales_invoice.js)
doctype_js = {
    "Sales Invoice": "public/js/sales_invoice.js",
}

# Solo actúan en compañías con un Emisor CFDI activo (cfdi_mx/eventos.py)
doc_events = {
    "Sales Invoice": {
        "validate": "cfdi_mx.eventos.validar_factura",
        "on_submit": "cfdi_mx.eventos.al_enviar_factura",
        "before_cancel": "cfdi_mx.eventos.antes_de_cancelar_factura",
    },
    "Payment Entry": {
        "validate": "cfdi_mx.eventos.validar_pago",
    },
}
