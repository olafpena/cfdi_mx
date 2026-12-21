"""De la Factura Global CFDI al diccionario de xml40.construir.

Un concepto "Venta" por factura incluida (dos si mezcla artículos con y sin impuesto), con el
folio de la factura en NoIdentificacion, como pide la guía de llenado del SAT.

La nota de crédito (devolución, descuento o bonificación) de una venta que ya va en una global
timbrada sigue el apéndice 2 de esa guía: egreso a PUBLICO EN GENERAL con uso G02, relacionado (01)
con el UUID de la global, sin InformacionGlobal, y un concepto 84111506 con el folio de la venta.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from cfdi_mx.campos import PUE, TIMBRADO
from cfdi_mx.comprobante.datos import (
    NOMBRE_PUBLICO_GENERAL, REGIMEN_PUBLICO_GENERAL, RFC_PUBLICO_GENERAL, TOLERANCIA_TOTAL, USO_DEVOLUCION,
    USO_PUBLICO_GENERAL, faltantes, impuestos_de_factura)
from cfdi_mx.comprobante.xml40 import calcular

CLAVE_VENTA, UNIDAD_VENTA = "01010101", "ACT"
CLAVE_DEVOLUCION, DESCRIPCION_DEVOLUCION = "84111506", "Devolución, descuento o bonificación"


def _receptor(emisor, uso_cfdi) -> dict:
    return {"rfc": RFC_PUBLICO_GENERAL, "nombre": NOMBRE_PUBLICO_GENERAL, "domicilio_fiscal": emisor.lugar_expedicion,
            "regimen_fiscal": REGIMEN_PUBLICO_GENERAL, "uso_cfdi": uso_cfdi}


def _conceptos(si, emisor, clave=CLAVE_VENTA, descripcion="Venta", folio=None) -> list[dict]:
    """Un concepto por objeto de impuesto, con el neto de la factura (en positivo, también si es devolución)."""
    netos = OrderedDict()
    for i in si.items:
        objeto = frappe.get_cached_value("Item", i.item_code, "objeto_impuesto") or "02"
        netos[objeto] = netos.get(objeto, 0) + flt(i.net_amount, 2)
    impuestos = impuestos_de_factura(si, emisor)
    conceptos = []
    for objeto, neto in netos.items():
        neto = abs(flt(neto, 2))
        concepto = {"clave_prod_serv": clave, "no_identificacion": folio or si.name, "cantidad": 1,
                    "clave_unidad": UNIDAD_VENTA, "descripcion": descripcion, "valor_unitario": neto,
                    "importe": neto, "objeto_imp": objeto, "traslados": [], "retenciones": []}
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
        "receptor": _receptor(emisor, USO_PUBLICO_GENERAL),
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


def nota_de_global(si, emisor, factura_global) -> dict:
    """Nota de crédito (egreso) de una venta timbrada en la factura global `factura_global`."""
    if errores := faltantes(si):
        frappe.throw(_("Falta para timbrar:") + "<ul><li>" + "</li><li>".join(errores) + "</li></ul>",
                     title=_("Datos fiscales incompletos"))
    g = frappe.db.get_value("Factura Global CFDI", factura_global, ["estado_cfdi", "uuid_cfdi"], as_dict=True)
    if g.estado_cfdi != TIMBRADO:
        frappe.throw(_("La factura {0} está en la factura global {1}, que no tiene un CFDI timbrado. Timbra la global "
                       "primero, o cancélala para que la venta quede suelta.").format(si.return_against, factura_global))
    if si.currency != "MXN":
        frappe.throw(_("La nota de crédito de una venta en factura global va en pesos."))
    datos = {
        "serie": emisor.serie, "folio": si.name, "fecha": now_datetime().strftime("%Y-%m-%dT%H:%M:%S"),
        "forma_pago": si.forma_pago_sat, "metodo_pago": PUE, "moneda": "MXN", "tipo_comprobante": "E",
        "exportacion": "01", "lugar_expedicion": emisor.lugar_expedicion,
        "emisor": {"rfc": emisor.rfc, "nombre": emisor.nombre_fiscal, "regimen_fiscal": emisor.regimen_fiscal},
        "receptor": _receptor(emisor, USO_DEVOLUCION),
        "relacionados": {"tipo_relacion": "01", "uuids": [g.uuid_cfdi]},
        "conceptos": _conceptos(si, emisor, CLAVE_DEVOLUCION, DESCRIPCION_DEVOLUCION, si.return_against),
    }
    calcular(datos)
    total = abs(flt(si.grand_total))
    if abs(float(datos["total"]) - total) > TOLERANCIA_TOTAL * len(datos["conceptos"]) + 0.001:
        frappe.throw(_("El total del CFDI ({0}) no cuadra con el de la nota de crédito ({1}). Revisa que sus "
                       "impuestos sean los del Emisor CFDI.").format(datos["total"], flt(total, 2)))
    return datos
