"""De la Sales Invoice de ERPNext al diccionario de xml40.construir.

Cada concepto es un renglón de la factura con su importe neto (net_rate/net_amount: ya
sin el descuento global de la factura), así que el XML no lleva el atributo Descuento.
Los impuestos son los renglones de la tabla de impuestos cuyas cuentas están en el Emisor
CFDI (IVA trasladado, IVA retenido, ISR retenido), aplicados a todos los conceptos con
ObjetoImp 02. Al final se compara el total del XML con el de la factura.
"""

import unicodedata

import frappe
from frappe import _
from frappe.utils import flt, now_datetime, strip_html

from cfdi_mx.campos import PPD
from cfdi_mx.comprobante.xml40 import ISR, IVA, calcular

RFC_PUBLICO_GENERAL = "XAXX010101000"
RFC_EXTRANJERO = "XEXX010101000"
FORMA_POR_DEFINIR = "99"
TOLERANCIA_TOTAL = 0.01
# Con el RFC genérico el SAT fija régimen y uso, y el domicilio fiscal es el lugar de expedición
NOMBRE_PUBLICO_GENERAL = "PUBLICO EN GENERAL"
REGIMEN_PUBLICO_GENERAL = "616"
USO_PUBLICO_GENERAL = "S01"
# Notas de crédito con el RFC genérico, sueltas o de una venta en una factura global (como en el
# apéndice 2 de la guía de llenado del CFDI global)
USO_DEVOLUCION = "G02"


def es_publico_general(rfc) -> bool:
    return (rfc or "").strip().upper() == RFC_PUBLICO_GENERAL


def _sin_acentos(texto) -> str:
    return "".join(x for x in unicodedata.normalize("NFD", texto) if not unicodedata.combining(x)).upper().strip()


def datos_fiscales_faltantes(cliente, nombre) -> list[str]:
    """RFC, régimen y código postal del cliente; con el RFC genérico solo hace falta el RFC."""
    if not cliente.get("tax_id"):
        return [_("RFC (Tax ID) del cliente {0}. Si no lo da, captura el genérico {1}").format(nombre, RFC_PUBLICO_GENERAL)]
    if es_publico_general(cliente.get("tax_id")):
        return []
    return [_("{0} del cliente {1}").format(etiqueta, nombre) for campo, etiqueta in (
        ("regimen_fiscal", _("Régimen fiscal")), ("codigo_postal_fiscal", _("Código postal fiscal")))
        if not cliente.get(campo)]


def global_de_devolucion(si):
    """La Factura Global CFDI de la venta que devuelve `si`, si es una nota de crédito de una venta en una global."""
    if si.get("is_return") and si.get("return_against"):
        return frappe.db.get_value("Sales Invoice", si.return_against, "factura_global")


def uso_publico_general(devolucion) -> str:
    return USO_DEVOLUCION if devolucion else USO_PUBLICO_GENERAL


def receptor(cliente, emisor, uso_cfdi=None, devolucion=False) -> dict:
    general = es_publico_general(cliente.tax_id)
    return {
        "rfc": cliente.tax_id.strip().upper(),
        "nombre": (cliente.nombre_fiscal or cliente.customer_name).strip().upper(),
        "domicilio_fiscal": emisor.lugar_expedicion if general else cliente.codigo_postal_fiscal,
        "regimen_fiscal": REGIMEN_PUBLICO_GENERAL if general else cliente.regimen_fiscal,
        "uso_cfdi": uso_publico_general(devolucion) if general else uso_cfdi,
    }


def faltantes(si) -> list[str]:
    """Lo que le falta a la factura (y a su cliente y artículos) para timbrar."""
    errores = []
    cliente = frappe.db.get_value("Customer", si.customer,
                                  ["tax_id", "regimen_fiscal", "codigo_postal_fiscal"], as_dict=True)
    errores += datos_fiscales_faltantes(cliente, si.customer)
    if global_de_devolucion(si):
        # Va como un solo concepto de devolución (datos_global.nota_de_global): no usa las claves de los artículos
        if si.metodo_pago_sat == PPD:
            errores.append(_("Método de pago PUE: la nota de crédito de una venta en factura global se paga en una "
                             "exhibición"))
        elif not si.forma_pago_sat:
            errores.append(_("Forma de pago de la factura (cómo se devolvió el dinero)"))
        return errores
    if not si.uso_cfdi and not es_publico_general(cliente.tax_id):
        errores.append(_("Uso CFDI de la factura"))
    if si.metodo_pago_sat != PPD and not si.forma_pago_sat:
        errores.append(_("Forma de pago de la factura"))
    for item in {i.item_code for i in si.items}:
        if not frappe.db.get_value("Item", item, "clave_producto_sat"):
            errores.append(_("Clave producto o servicio SAT del artículo {0}").format(item))
    for uom in {i.uom for i in si.items}:
        if not frappe.db.get_value("UOM", uom, "clave_unidad_sat"):
            errores.append(_("Clave unidad SAT de la unidad {0}").format(uom))
    return errores


def impuestos_de_factura(si, emisor):
    """[(lista, impuesto, tasa)] de los renglones de impuestos que van al CFDI."""
    cuentas = {
        emisor.cuenta_iva_trasladado: ("traslados", IVA),
        emisor.cuenta_iva_retenido: ("retenciones", IVA),
        emisor.cuenta_isr_retenido: ("retenciones", ISR),
    }
    cuentas.pop(None, None)
    impuestos = []
    for t in si.taxes:
        if t.account_head not in cuentas:
            continue
        if t.charge_type != "On Net Total":
            frappe.throw(_("El impuesto {0} debe calcularse sobre el total neto para ir al CFDI.").format(t.account_head))
        lista, impuesto = cuentas[t.account_head]
        impuestos.append((lista, impuesto, abs(flt(t.rate)) / 100))
    return impuestos


def comprobante_de_factura(si, emisor) -> dict:
    if factura_global := global_de_devolucion(si):
        from cfdi_mx.comprobante.datos_global import nota_de_global

        return nota_de_global(si, emisor, factura_global)
    if errores := faltantes(si):
        frappe.throw(_("Falta para timbrar:") + "<ul><li>" + "</li><li>".join(errores) + "</li></ul>",
                     title=_("Datos fiscales incompletos"))

    cliente = frappe.get_cached_doc("Customer", si.customer)
    if es_publico_general(cliente.tax_id) and _sin_acentos(
            cliente.nombre_fiscal or cliente.customer_name) == NOMBRE_PUBLICO_GENERAL:
        frappe.throw(_("Una venta a {0} va en una Factura Global CFDI. Para facturarla sola, pon el nombre del "
                       "cliente en Nombre fiscal.").format(NOMBRE_PUBLICO_GENERAL), title=_("Público en general"))
    impuestos = impuestos_de_factura(si, emisor)
    conceptos = []
    for i in si.items:
        item = frappe.get_cached_value("Item", i.item_code, ["clave_producto_sat", "objeto_impuesto"], as_dict=True)
        objeto = item.objeto_impuesto or "02"
        concepto = {
            "clave_prod_serv": item.clave_producto_sat,
            "no_identificacion": i.item_code,
            "cantidad": flt(i.qty, 6),
            "clave_unidad": frappe.get_cached_value("UOM", i.uom, "clave_unidad_sat"),
            "unidad": i.uom,
            "descripcion": (strip_html(i.description or "") or i.item_name).strip()[:1000],
            "valor_unitario": flt(i.net_rate, 6),
            "importe": flt(i.net_amount, 2),
            "objeto_imp": objeto,
            "traslados": [], "retenciones": [],
        }
        if objeto == "02":
            for lista, impuesto, tasa in impuestos:
                concepto[lista].append({"impuesto": impuesto, "tipo_factor": "Tasa", "tasa_o_cuota": tasa})
        conceptos.append(concepto)

    datos = {
        "serie": emisor.serie,
        "folio": si.name,
        # El SAT acepta la fecha hasta 72 horas antes del timbrado: la del momento de timbrar
        "fecha": now_datetime().strftime("%Y-%m-%dT%H:%M:%S"),
        "forma_pago": FORMA_POR_DEFINIR if si.metodo_pago_sat == PPD else si.forma_pago_sat,
        "metodo_pago": si.metodo_pago_sat,
        "moneda": si.currency,
        "tipo_cambio": si.conversion_rate if si.currency != "MXN" else None,
        "tipo_comprobante": "E" if si.is_return else "I",
        "exportacion": si.exportacion or "01",
        "lugar_expedicion": emisor.lugar_expedicion,
        "emisor": {"rfc": emisor.rfc, "nombre": emisor.nombre_fiscal, "regimen_fiscal": emisor.regimen_fiscal},
        "receptor": receptor(cliente, emisor, si.uso_cfdi, devolucion=si.is_return),
        "conceptos": conceptos,
    }

    if si.is_return:
        # Nota de crédito: valores positivos, relacionada (01) con la factura original
        for c in conceptos:
            c["cantidad"], c["importe"] = abs(c["cantidad"]), abs(c["importe"])
        uuid = frappe.db.get_value("Sales Invoice", si.return_against, "uuid_cfdi")
        if not uuid:
            frappe.throw(_("La factura {0} que se devuelve no está timbrada.").format(si.return_against))
        datos["relacionados"] = {"tipo_relacion": "01", "uuids": [uuid]}

    calcular(datos)
    total_factura = abs(flt(si.grand_total))
    if abs(float(datos["total"]) - total_factura) > TOLERANCIA_TOTAL:
        frappe.throw(_("El total del CFDI ({0}) no cuadra con el de la factura ({1}). Revisa que los "
                       "impuestos de la factura sean los del Emisor CFDI y que no haya redondeo.")
                     .format(datos["total"], total_factura))
    return datos
