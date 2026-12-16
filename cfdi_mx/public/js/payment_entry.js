// Complemento de pago en el cobro; los botones y sus acciones están en cfdi.js
frappe.ui.form.on("Payment Entry", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || frm.doc.payment_type !== "Receive") return;
		frappe.xcall("cfdi_mx.timbrado.pago_requiere_complemento", { pago: frm.doc.name }).then((requiere) => {
			if (!requiere && !frm.doc.comprobante_cfdi) return;
			cfdi_mx.botones(frm, {
				etiqueta: __("Timbrar complemento de pago"),
				// Cancelado: el cobro sigue vigente y necesita otro complemento
				por_timbrar: requiere ? ["Sin timbrar", "Error", "Cancelado"] : [],
			});
		});
	},
});
