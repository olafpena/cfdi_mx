// Los botones CFDI (timbrar, cancelar, PDF) están en public/js/cfdi.js
frappe.ui.form.on("Factura Global CFDI", {
	setup(frm) {
		frm.set_query("factura", "facturas", () => ({
			filters: { docstatus: 1, company: frm.doc.company, is_return: 0, factura_global: ["is", "not set"] },
		}));
	},

	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		cfdi_mx.botones(frm, { etiqueta: __("Timbrar"), por_timbrar: ["Sin timbrar", "Error"] });
	},

	traer_facturas(frm) {
		if (!frm.doc.company || !frm.doc.fecha) {
			frappe.msgprint(__("Elige la compañía y la fecha."));
			return;
		}
		frm.call({ doc: frm.doc, method: "traer", freeze: true }).then((r) => {
			frm.refresh_fields();
			frm.dirty();
			frappe.show_alert({
				message: r.message ? __("{0} factura(s) del periodo", [r.message]) : __("No hay ventas a público en general por facturar en el periodo"),
				indicator: r.message ? "green" : "orange",
			});
		});
	},
});
