"""De la Factura Global CFDI al diccionario de xml40.construir.

Un concepto "Venta" por factura incluida (dos si mezcla artículos con y sin impuesto), con el
folio de la factura en NoIdentificacion, como pide la guía de llenado del SAT.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from cfdi_mx.comprobante.datos import (
    NOMBRE_PUBLICO_GENERAL, REGIMEN_PUBLICO_GENERAL, RFC_PUBLICO_GENERAL, TOLERANCIA_TOTAL, USO_PUBLICO_GENERAL,
    impuestos_de_factura)
from cfdi_mx.comprobante.xml40 import calcular

CLAVE_VENTA, UNIDAD_VENTA = "01010101", "ACT"


def _conceptos(si, emisor) -> list[dict]:
    netos = OrderedDict()
    for i in si.items:
        objeto = frappe.get_cached_value("Item", i.item_code, "objeto_impuesto") or "02"
        netos[objeto] = netos.get(objeto, 0) + flt(i.net_amount, 2)
    impuestos = impuestos_de_factura(si, emisor)
    conceptos = []
    for objeto, neto in netos.items():
        concepto = {"clave_prod_serv": CLAVE_VENTA, "no_identificacion": si.name, "cantidad": 1,
                    "clave_unidad": UNIDAD_VENTA, "descripcion": "Venta", "valor_unitario": flt(neto, 2),
                    "importe": flt(neto, 2), "objeto_imp": objeto, "traslados": [], "retenciones": []}
        if objeto == "02":
            for lista, impuesto, tasa in impuestos:
                concepto[lista].append({"impuesto": impuesto, "tipo_factor": "Tasa", "tasa_o_cuota": tasa})
        conceptos.append(concepto)
    return conceptos


def comprobante_global(doc, emisor) -> dict:
    facturas = [frappe.get_doc("Sales Invoice", f.factura) for f in doc.facturas]
    datos = {
        "serie": emisor.serie, "folio": doc.name, "fecha": now_datetime().strftime("%Y-%m-%dT%H:%M:%S"),
        "forma_pago": doc.forma_pago_sat, "metodo_pago": "PUE", "moneda": "MXN", "tipo_comprobante": "I",
        "exportacion": "01", "lugar_expedicion": emisor.lugar_expedicion,
        "emisor": {"rfc": emisor.rfc, "nombre": emisor.nombre_fiscal, "regimen_fiscal": emisor.regimen_fiscal},
        "receptor": {"rfc": RFC_PUBLICO_GENERAL, "nombre": NOMBRE_PUBLICO_GENERAL,
                     "domicilio_fiscal": emisor.lugar_expedicion, "regimen_fiscal": REGIMEN_PUBLICO_GENERAL,
                     "uso_cfdi": USO_PUBLICO_GENERAL},
        "informacion_global": {"periodicidad": doc.periodicidad[:2], "meses": f"{doc.mes:02d}", "anio": doc.anio},
        "conceptos": [c for si in facturas for c in _conceptos(si, emisor)],
    }
    calcular(datos)
    # Cada factura puede diferir un centavo por el redondeo del impuesto por renglón
    total = sum(flt(si.grand_total) for si in facturas)
    if abs(float(datos["total"]) - total) > TOLERANCIA_TOTAL * len(facturas) + 0.001:
        frappe.throw(_("El total del CFDI ({0}) no cuadra con el de las facturas ({1}). Revisa que sus impuestos "
                       "sean los del Emisor CFDI.").format(datos["total"], flt(total, 2)))
    return datos
