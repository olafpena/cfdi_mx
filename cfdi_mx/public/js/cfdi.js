// Timbrar, cancelar y ver el CFDI: común a la factura, el cobro y la factura global (cfdi_mx/timbrado.py)
frappe.provide("cfdi_mx");

cfdi_mx.metodos = {
	"Sales Invoice": {
		timbrar: "cfdi_mx.timbrado.timbrar_factura", cancelar: "cfdi_mx.timbrado.cancelar_cfdi", argumento: "factura",
	},
	"Payment Entry": {
		timbrar: "cfdi_mx.timbrado.timbrar_pago", cancelar: "cfdi_mx.timbrado.cancelar_cfdi_pago", argumento: "pago",
	},
	"Factura Global CFDI": {
		timbrar: "cfdi_mx.timbrado.timbrar_global", cancelar: "cfdi_mx.timbrado.cancelar_cfdi_global",
		argumento: "factura_global",
	},
};

cfdi_mx.botones = function (frm, { etiqueta, por_timbrar }) {
	const estado = frm.doc.estado_cfdi || "Sin timbrar";
	const grupo = __("CFDI");

	if (por_timbrar.includes(estado)) {
		frm.add_custom_button(etiqueta, () => cfdi_mx.timbrar(frm), grupo);
	}
	if (["Timbrado", "Cancelación en proceso"].includes(estado)) {
		frm.add_custom_button(__("Cancelar CFDI"), () => cfdi_mx.cancelar(frm), grupo);
	}
	if (["Timbrado", "Cancelación en proceso", "Cancelado"].includes(estado)) {
		frm.add_custom_button(__("PDF"), () => cfdi_mx.pdf(frm), grupo);
	}
	if (frm.doc.comprobante_cfdi) {
		frm.add_custom_button(__("Comprobante y XML"), () =>
			frappe.set_route("Form", "Comprobante CFDI", frm.doc.comprobante_cfdi), grupo);
	}
};

cfdi_mx.pdf = function (frm) {
	const parametros = new URLSearchParams({ doctype: frm.doctype, name: frm.doc.name });
	window.open(`/api/method/cfdi_mx.timbrado.descargar_pdf?${parametros}`);
};

cfdi_mx.timbrar = function (frm) {
	const m = cfdi_mx.metodos[frm.doctype];
	frappe.call({
		method: m.timbrar,
		args: { [m.argumento]: frm.doc.name },
		freeze: true,
		freeze_message: __("Timbrando…"),
		callback: (r) => {
			frappe.show_alert({ message: __("CFDI timbrado: {0}", [r.message]), indicator: "green" });
			frm.reload_doc();
		},
		error: () => frm.reload_doc(),
	});
};

cfdi_mx.cancelar = function (frm) {
	const m = cfdi_mx.metodos[frm.doctype];
	const dialogo = new frappe.ui.Dialog({
		title: __("Cancelar CFDI {0}", [frm.doc.uuid_cfdi]),
		fields: [
			{
				fieldname: "motivo", label: __("Motivo"), fieldtype: "Select", reqd: 1,
				options: [
					{ value: "02", label: __("02 Comprobante emitido con errores sin relación") },
					{ value: "01", label: __("01 Comprobante emitido con errores con relación") },
					{ value: "03", label: __("03 No se llevó a cabo la operación") },
					{ value: "04", label: __("04 Operación nominativa relacionada en una factura global") },
				],
				default: "02",
			},
			{
				fieldname: "uuid_sustitucion", label: __("UUID del CFDI que lo sustituye"), fieldtype: "Data",
				depends_on: "eval:doc.motivo === '01'", mandatory_depends_on: "eval:doc.motivo === '01'",
			},
		],
		primary_action_label: __("Cancelar ante el SAT"),
		primary_action(valores) {
			dialogo.hide();
			frappe.call({
				method: m.cancelar,
				args: { [m.argumento]: frm.doc.name, ...valores },
				freeze: true,
				freeze_message: __("Cancelando…"),
				callback: (r) => {
					frappe.show_alert({ message: __("CFDI: {0}", [r.message]), indicator: "orange" });
					frm.reload_doc();
				},
			});
		},
	});
	dialogo.show();
};
