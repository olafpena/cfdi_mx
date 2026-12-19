from collections import Counter

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, flt, get_first_day, get_last_day, getdate

from cfdi_mx.campos import PPD, SIN_TIMBRAR
from cfdi_mx.comprobante.datos import FORMA_POR_DEFINIR, es_publico_general
from cfdi_mx.comprobante.datos_pago import VIGENTES


def periodo(periodicidad, fecha):
    """(desde, hasta) del periodo que contiene la fecha."""
    fecha = getdate(fecha)
    clave = periodicidad[:2]
    if clave == "02":
        lunes = add_days(fecha, -fecha.weekday())
        return lunes, add_days(lunes, 6)
    if clave == "03":
        if fecha.day <= 15:
            return get_first_day(fecha), fecha.replace(day=15)
        return fecha.replace(day=16), get_last_day(fecha)
    if clave == "04":
        return get_first_day(fecha), get_last_day(fecha)
    return fecha, fecha


class FacturaGlobalCFDI(Document):
    def validate(self):
        self.desde, self.hasta = periodo(self.periodicidad, self.fecha)
        self.mes, self.anio = getdate(self.hasta).month, getdate(self.hasta).year
        self.revisar_facturas()
        self.total = sum(flt(f.total) for f in self.facturas)
        if not self.forma_pago_sat or self.forma_pago_sat == FORMA_POR_DEFINIR:
            self.forma_pago_sat = self._forma_de_mayor_importe()

    def _forma_de_mayor_importe(self):
        importes = Counter()
        for f in self.facturas:
            if forma := frappe.db.get_value("Sales Invoice", f.factura, "forma_pago_sat"):
                importes[forma] += flt(f.total)
        return importes.most_common(1)[0][0] if importes else None

    def revisar_facturas(self):
        errores, vistas = [], set()
        for f in self.facturas:
            si = frappe.db.get_value("Sales Invoice", f.factura, [
                "name", "company", "docstatus", "posting_date", "customer", "grand_total", "currency", "is_return",
                "metodo_pago_sat", "estado_cfdi", "factura_global"], as_dict=True, for_update=bool(self.docstatus))
            f.fecha, f.cliente, f.total = si.posting_date, si.customer, si.grand_total
            if motivo := (_("está repetida") if f.factura in vistas else self._motivo_para_excluir(si)):
                errores.append(_("{0} {1}").format(f.factura, motivo))
            vistas.add(f.factura)
        if errores:
            frappe.throw("<ul><li>" + "</li><li>".join(errores) + "</li></ul>",
                         title=_("Facturas que no pueden ir en la global"))

    def _motivo_para_excluir(self, si):
        if si.docstatus != 1:
            return _("no está enviada")
        if si.company != self.company:
            return _("es de otra compañía")
        if si.is_return or frappe.db.exists("Sales Invoice", {"return_against": si.name, "docstatus": 1}):
            return _("es o tiene una devolución")
        if si.factura_global and si.factura_global != self.name:
            return _("ya está en la factura global {0}").format(si.factura_global)
        if si.estado_cfdi in VIGENTES:
            return _("ya está timbrada")
        if not es_publico_general(frappe.db.get_value("Customer", si.customer, "tax_id")):
            return _("no es de un cliente con el RFC genérico")
        if si.metodo_pago_sat == PPD:
            return _("es PPD (a crédito)")
        if si.currency != "MXN":
            return _("no está en pesos (MXN)")
        if not getdate(self.desde) <= getdate(si.posting_date) <= getdate(self.hasta):
            return _("es de otro periodo ({0})").format(frappe.format(si.posting_date, "Date"))
        return None

    @frappe.whitelist()
    def traer(self):
        """Pone en la tabla las facturas del periodo a clientes con el RFC genérico que siguen sin timbrar."""
        self.check_permission("write")
        if self.docstatus:
            frappe.throw(_("La factura global ya está enviada."))
        self.desde, self.hasta = periodo(self.periodicidad, self.fecha)
        self.set("facturas", [])
        clientes = [c.name for c in frappe.get_all("Customer", filters={"tax_id": ["like", "%XAXX010101000%"]},
                                                   fields=["name", "tax_id"]) if es_publico_general(c.tax_id)]
        for si in frappe.get_list("Sales Invoice", filters={
                "company": self.company, "docstatus": 1, "posting_date": ["between", [self.desde, self.hasta]],
                "customer": ["in", clientes or ["-"]]}, order_by="posting_date, name", limit_page_length=0, fields=[
                "name", "company", "docstatus", "posting_date", "customer", "grand_total", "currency", "is_return",
                "metodo_pago_sat", "estado_cfdi", "factura_global"]):
            if not self._motivo_para_excluir(si):
                self.append("facturas", {"factura": si.name, "fecha": si.posting_date, "cliente": si.customer,
                                         "total": si.grand_total})
        self.total = sum(flt(f.total) for f in self.facturas)
        self.forma_pago_sat = self._forma_de_mayor_importe()
        return len(self.facturas)

    def before_submit(self):
        if not self.facturas:
            frappe.throw(_("Agrega al menos una factura."))
        if not self.forma_pago_sat:
            frappe.throw(_("Elige la forma de pago."))
        if getdate(self.hasta) > getdate():
            frappe.msgprint(_("El periodo termina el {0}. Las ventas que falten irán en otra factura global.").format(
                frappe.format(self.hasta, "Date")), indicator="orange")
        self.estado_cfdi = SIN_TIMBRAR

    def on_submit(self):
        for f in self.facturas:
            frappe.db.set_value("Sales Invoice", f.factura, "factura_global", self.name)

    def before_cancel(self):
        if self.estado_cfdi in VIGENTES:
            frappe.throw(_("La factura global tiene un CFDI vigente ({0}). Cancélalo primero ante el SAT con el botón "
                           "CFDI > Cancelar CFDI.").format(self.uuid_cfdi))
        # Las facturas solo apuntan aquí; al cancelar se sueltan
        self.ignore_linked_doctypes = ["Sales Invoice", "Comprobante CFDI"]

    def on_cancel(self):
        self.marcar_facturas(SIN_TIMBRAR, None, soltar=True)

    def marcar_facturas(self, estado, uuid, soltar=False):
        """Lleva el estado y el UUID de la global a sus facturas (con db_set, para que otras apps se enteren)."""
        for f in self.facturas:
            valores = {"estado_cfdi": estado, "uuid_cfdi": uuid}
            if soltar:
                valores["factura_global"] = None
            frappe.get_doc("Sales Invoice", f.factura).db_set(valores)
