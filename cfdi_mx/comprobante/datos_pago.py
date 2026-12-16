"""Del cobro de ERPNext (Payment Entry) al diccionario de pagos20.construir.

Solo entran las facturas PPD que paga el cobro. Parcialidad y saldo anterior salen de los
complementos vigentes de cada factura (tabla `documentos` del Comprobante CFDI), no de lo
que ERPNext tenga cobrado: así dos complementos nunca repiten parcialidad ni saldo.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt, getdate, now_datetime

from cfdi_mx.campos import CANCELACION_EN_PROCESO, PPD, TIMBRADO
from cfdi_mx.comprobante import pagos20
from cfdi_mx.comprobante.datos import FORMA_POR_DEFINIR

VIGENTES = (TIMBRADO, CANCELACION_EN_PROCESO)


def facturas_ppd(pe) -> OrderedDict:
    """{factura: importe aplicado} de las facturas PPD enviadas que paga el cobro."""
    if pe.payment_type != "Receive" or pe.party_type != "Customer":
        return OrderedDict()
    aplicado = OrderedDict()
    for r in pe.references:
        if r.reference_doctype == "Sales Invoice" and flt(r.allocated_amount) > 0:
            aplicado[r.reference_name] = flt(aplicado.get(r.reference_name, 0) + flt(r.allocated_amount), 2)
    ppd = set(frappe.get_all("Sales Invoice", filters={
        "name": ["in", list(aplicado) or ["-"]], "metodo_pago_sat": PPD, "docstatus": 1, "is_return": 0}, pluck="name"))
    return OrderedDict((f, monto) for f, monto in aplicado.items() if f in ppd)


def complementos_vigentes(factura) -> list[dict]:
    """Renglones de los complementos de pago vigentes de una factura."""
    return frappe.db.sql("""
        select d.parcialidad, d.importe_pagado, c.name, c.referencia_name
        from `tabDocumento Pagado CFDI` d join `tabComprobante CFDI` c on c.name = d.parent
        where d.factura = %s and c.tipo = 'P' and c.estado in %s
        order by d.parcialidad""", (factura, VIGENTES), as_dict=True)


def _cobro_anterior_sin_complemento(pe, factura):
    return frappe.db.sql("""
        select p.name from `tabPayment Entry` p join `tabPayment Entry Reference` r on r.parent = p.name
        where r.reference_doctype = 'Sales Invoice' and r.reference_name = %(factura)s and r.allocated_amount > 0
          and p.docstatus = 1 and p.payment_type = 'Receive' and p.name != %(pago)s
          and (p.posting_date < %(fecha)s or (p.posting_date = %(fecha)s and p.creation < %(creado)s))
          and ifnull(p.estado_cfdi, '') not in %(vigentes)s
        order by p.posting_date, p.creation limit 1""", {
        "factura": factura, "pago": pe.name, "fecha": pe.posting_date, "creado": pe.creation, "vigentes": VIGENTES})


def _errores(pe, facturas, cliente) -> list[str]:
    errores = []
    if not facturas:
        return [_("El cobro {0} no paga ninguna factura PPD: no lleva complemento de pago.").format(pe.name)]
    for campo, etiqueta in (("tax_id", _("RFC (Tax ID)")), ("regimen_fiscal", _("Régimen fiscal")),
                            ("codigo_postal_fiscal", _("Código postal fiscal"))):
        if not cliente.get(campo):
            errores.append(_("{0} del cliente {1}").format(etiqueta, pe.party))
    if not pe.forma_pago_sat or pe.forma_pago_sat == FORMA_POR_DEFINIR:
        errores.append(_("Forma de pago SAT del cobro (no puede ser 99)"))
    if getdate(pe.posting_date) > getdate():
        errores.append(_("El cobro tiene fecha futura: {0}").format(frappe.format(pe.posting_date, "Date")))
    if pe.paid_from_account_currency != "MXN":
        errores.append(_("Por ahora solo se timbran complementos de pago en pesos (MXN)"))
    for f in facturas:
        si = frappe.db.get_value("Sales Invoice", f, ["estado_cfdi", "currency"], as_dict=True)
        if si.currency != "MXN":
            errores.append(_("La factura {0} no está en pesos (MXN)").format(f))
        if si.estado_cfdi != TIMBRADO:
            errores.append(_("Timbra primero la factura {0}").format(f))
        elif anterior := _cobro_anterior_sin_complemento(pe, f):
            errores.append(_("Timbra primero el complemento del cobro {0}, que es anterior y paga la misma factura {1}")
                           .format(anterior[0][0], f))
    return errores


def _xml_de(factura):
    comprobante = frappe.db.get_value("Sales Invoice", factura, "comprobante_cfdi")
    url = frappe.db.get_value("Comprobante CFDI", comprobante, "xml")
    if not url:
        frappe.throw(_("La factura {0} no tiene su XML timbrado.").format(factura))
    return frappe.get_doc("File", {"file_url": url}).get_content()


def _notas_de_credito(factura) -> float:
    """Lo que bajaron el saldo las notas de crédito timbradas de la factura."""
    return sum(abs(flt(t)) for t in frappe.get_all("Sales Invoice", filters={
        "return_against": factura, "is_return": 1, "docstatus": 1, "estado_cfdi": TIMBRADO}, pluck="grand_total"))


def _fecha_de_pago(pe, ahora) -> str:
    """El SAT pide hora y ERPNext solo guarda el día: las 12:00, o la hora actual si aún no son."""
    hora = "12:00:00"
    if getdate(pe.posting_date) == ahora.date():
        hora = min(hora, ahora.strftime("%H:%M:%S"))
    return f"{getdate(pe.posting_date).isoformat()}T{hora}"


def comprobante_de_pago(pe, emisor) -> dict:
    facturas = facturas_ppd(pe)
    # Un complemento a la vez por factura: parcialidad y saldo dependen de los anteriores
    for f in sorted(facturas):
        frappe.db.get_value("Sales Invoice", f, "name", for_update=True)
    cliente = frappe.get_cached_doc("Customer", pe.party) if pe.party_type == "Customer" else frappe._dict()
    if errores := _errores(pe, facturas, cliente):
        frappe.throw(_("Falta para timbrar:") + "<ul><li>" + "</li><li>".join(errores) + "</li></ul>",
                     title=_("Complemento de pago"))

    documentos = []
    for f, pagado in facturas.items():
        factura = pagos20.datos_factura(_xml_de(f))
        previos = complementos_vigentes(f)
        saldo = flt(float(factura["total"]) - _notas_de_credito(f) - sum(flt(p.importe_pagado) for p in previos), 2)
        if pagado > saldo:
            frappe.throw(_("El cobro aplica {0} a la factura {1}, pero ante el SAT su saldo es {2}. Revisa los "
                           "complementos y notas de crédito de la factura.").format(
                frappe.format(pagado, {"fieldtype": "Currency"}), f, frappe.format(saldo, {"fieldtype": "Currency"})))
        documentos.append({"nombre": f, "factura": factura, "pagado": pagado, "saldo_anterior": saldo,
                           "parcialidad": max((p.parcialidad for p in previos), default=0) + 1})

    ahora = now_datetime()
    return pagos20.calcular({
        "folio": pe.name,
        "fecha": ahora.strftime("%Y-%m-%dT%H:%M:%S"),
        "lugar_expedicion": emisor.lugar_expedicion,
        "emisor": {"rfc": emisor.rfc, "nombre": emisor.nombre_fiscal, "regimen_fiscal": emisor.regimen_fiscal},
        "receptor": {
            "rfc": cliente.tax_id.strip().upper(),
            "nombre": (cliente.nombre_fiscal or cliente.customer_name).strip().upper(),
            "domicilio_fiscal": cliente.codigo_postal_fiscal,
            "regimen_fiscal": cliente.regimen_fiscal,
        },
        "pago": {"fecha": _fecha_de_pago(pe, ahora), "forma_pago": pe.forma_pago_sat,
                 "num_operacion": (pe.reference_no or "").replace("|", " ").strip()[:100]},
        "documentos": documentos,
    })


def anticipos(pe, facturas) -> list[str]:
    """Facturas emitidas después del cobro: fiscalmente puede ser un anticipo, que lleva otro procedimiento."""
    return frappe.get_all("Sales Invoice", filters={
        "name": ["in", list(facturas) or ["-"]], "posting_date": [">", pe.posting_date]}, pluck="name")
