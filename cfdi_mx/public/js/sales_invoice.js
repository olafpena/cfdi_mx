// CFDI en la factura; los botones y sus acciones están en cfdi.js
frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1) return;
		// Sin leer el Emisor CFDI directo: el usuario de ventas no tiene permiso sobre él
		frappe.xcall("cfdi_mx.cfdi.doctype.emisor_cfdi.emisor_cfdi.emisor_de", { company: frm.doc.company }).then((emisor) => {
			if (!emisor) return;
			if (frm.doc.factura_global) {
				frm.add_custom_button(__("Factura global"), () =>
					frappe.set_route("Form", "Factura Global CFDI", frm.doc.factura_global), __("CFDI"));
				return;
			}
			cfdi_mx.botones(frm, { etiqueta: __("Timbrar"), por_timbrar: ["Sin timbrar", "Error"] });
		});
	},
});
