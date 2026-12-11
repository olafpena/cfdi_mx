// CFDI en la factura: Timbrar, Cancelar CFDI y XML (cfdi_mx/timbrado.py)
frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		// Sin leer el Emisor CFDI directo: el usuario de ventas no tiene permiso sobre él
		frappe.xcall("cfdi_mx.cfdi.doctype.emisor_cfdi.emisor_cfdi.emisor_de", { company: frm.doc.company }).then((emisor) => {
			if (!emisor) return;
			const estado = frm.doc.estado_cfdi || "Sin timbrar";
			const grupo = __("CFDI");

			if (["Sin timbrar", "Error"].includes(estado)) {
				frm.add_custom_button(__("Timbrar"), () => timbrar(frm), grupo);
			}
			if (["Timbrado", "Cancelación en proceso"].includes(estado)) {
				frm.add_custom_button(__("Cancelar CFDI"), () => cancelar(frm), grupo);
			}
			if (frm.doc.comprobante_cfdi) {
				frm.add_custom_button(__("Comprobante y XML"), () =>
					frappe.set_route("Form", "Comprobante CFDI", frm.doc.comprobante_cfdi), grupo);
			}
		});
	},
});

function timbrar(frm) {
	frappe.call({
		method: "cfdi_mx.timbrado.timbrar_factura",
		args: { factura: frm.doc.name },
		freeze: true,
		freeze_message: __("Timbrando…"),
		callback: (r) => {
			frappe.show_alert({ message: __("CFDI timbrado: {0}", [r.message]), indicator: "green" });
			frm.reload_doc();
		},
		error: () => frm.reload_doc(),
	});
}

function cancelar(frm) {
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
				method: "cfdi_mx.timbrado.cancelar_cfdi",
				args: { factura: frm.doc.name, ...valores },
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
}
