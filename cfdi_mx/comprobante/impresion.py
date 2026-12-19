"""Representación impresa del CFDI: del XML timbrado a lo que pinta templates/cfdi_impreso.html.

Todo sale del XML, no de la factura de ERPNext: lo impreso siempre es lo que se timbró. Los
Print Format "CFDI Factura" y "CFDI Complemento de Pago" llaman a `cfdi_para_imprimir`.
El botón CFDI > PDF usa `descargar_pdf`: mismo contenido, con todo incrustado (logo y QR), así que
no depende de que wkhtmltopdf alcance el sitio por la red.
"""

import base64
import mimetypes
import re
from decimal import Decimal
from urllib.parse import quote

from lxml import etree

from cfdi_mx.comprobante.pagos20 import NS_PAGO
from cfdi_mx.comprobante.xml40 import IEPS, ISR, IVA, NS_CFDI, d

NS = {"cfdi": NS_CFDI, "pago": NS_PAGO, "tfd": "http://www.sat.gob.mx/TimbreFiscalDigital"}
URL_SAT = "https://verificacfdi.facturaelectronica.sat.gob.mx/default.aspx"
CON_CFDI = ("Sales Invoice", "Payment Entry", "Factura Global CFDI")
PERIODICIDADES = {"01": "Diaria", "02": "Semanal", "03": "Quincenal", "04": "Mensual", "05": "Bimestral"}
MESES = ("enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre "
         "enero-febrero marzo-abril mayo-junio julio-agosto septiembre-octubre noviembre-diciembre").split()
RFC_PAC_SIMULADO = "AAA010101AAA"

TIPOS = {"I": "Factura", "E": "Nota de crédito", "P": "Complemento de pago"}
IMPUESTOS = {IVA: "IVA", ISR: "ISR", IEPS: "IEPS"}
METODOS = {"PUE": "Pago en una sola exhibición", "PPD": "Pago en parcialidades o diferido"}
OBJETOS = {"01": "No objeto de impuesto", "02": "Sí objeto de impuesto", "03": "Sí objeto, no obligado al desglose",
           "04": "Sí objeto, no causa impuesto"}
RELACIONES = {"01": "Nota de crédito de los documentos relacionados", "02": "Nota de débito de los documentos relacionados",
              "03": "Devolución de mercancía", "04": "Sustitución de los CFDI previos", "07": "CFDI por aplicación de anticipo"}


def dinero(valor) -> str:
    return f"{d(valor):,.2f}"


def en_letra(total, moneda="MXN") -> str:
    """1276 -> MIL DOSCIENTOS SETENTA Y SEIS PESOS 00/100 M.N."""
    from num2words import num2words

    total = d(total).quantize(Decimal("0.01"))
    entero, centavos = int(total), int(total % 1 * 100)
    texto = num2words(entero, lang="es")
    # Ante sustantivo masculino: veintiún mil, treinta y un pesos
    texto = re.sub(r"veintiuno(?= mil|$)", "veintiún", texto)
    texto = re.sub(r"\buno(?= mil|$)", "un", texto)
    nombre, final = ("peso" if entero == 1 else "pesos", "M.N.") if moneda == "MXN" else ("", moneda)
    if nombre and re.search(r"(millón|millones)$", texto):
        nombre = f"de {nombre}"
    return " ".join(f"{texto} {nombre} {centavos:02d}/100 {final}".split()).upper()


def cadena_del_timbre(t) -> str:
    """Cadena original del complemento de certificación digital del SAT (TFD 1.1)."""
    campos = [t.get(a) for a in ("Version", "UUID", "FechaTimbrado", "RfcProvCertif", "Leyenda", "SelloCFD", "NoCertificadoSAT")]
    return "||" + "|".join(c for c in campos if c) + "||"


def url_verificacion(uuid, rfc_emisor, rfc_receptor, total, sello) -> str:
    """Dirección del código QR (Anexo 20): los últimos 8 caracteres del sello del emisor."""
    return (f"{URL_SAT}?id={uuid}&re={quote(rfc_emisor)}&rr={quote(rfc_receptor)}&tt={total}"
            f"&fe={quote(sello[-8:], safe='/+=')}")


def qr(texto) -> str:
    """PNG en base64 para un <img>."""
    import pyqrcode

    return pyqrcode.create(texto, error="M").png_as_base64_str(scale=5, quiet_zone=2)


def _porcentaje(tasa) -> str:
    return f"{(d(tasa) * 100).normalize():f}%"


def _impuestos(nodos, sufijo=""):
    return [{"nombre": IMPUESTOS.get(n.get(f"Impuesto{sufijo}"), n.get(f"Impuesto{sufijo}")),
             "tasa": "Exento" if n.get(f"TipoFactor{sufijo}") == "Exento"
             else _porcentaje(n.get(f"TasaOCuota{sufijo}")) if n.get(f"TasaOCuota{sufijo}") else "",
             "importe": dinero(n.get(f"Importe{sufijo}"))} for n in nodos]


def leer(xml: bytes | str) -> dict:
    """Lo que se imprime de un CFDI 4.0 timbrado (sin Frappe; las claves van sin descripción)."""
    raiz = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    t = raiz.find("cfdi:Complemento/tfd:TimbreFiscalDigital", NS)
    if t is None:
        raise ValueError("El XML no trae TimbreFiscalDigital.")
    emisor, receptor = raiz.find("cfdi:Emisor", NS), raiz.find("cfdi:Receptor", NS)
    relacionados = raiz.find("cfdi:CfdiRelacionados", NS)
    g = raiz.find("cfdi:InformacionGlobal", NS)
    tipo = raiz.get("TipoDeComprobante")
    sello = t.get("SelloCFD") or ""
    datos = {
        "tipo": tipo, "titulo": "Factura global" if g is not None else TIPOS.get(tipo, tipo),
        "periodo": None if g is None else f"{PERIODICIDADES.get(g.get('Periodicidad'), '')}, "
                                          f"{MESES[int(g.get('Meses')) - 1]} {g.get('Año')}",
        "serie": raiz.get("Serie"), "folio": raiz.get("Folio"),
        "fecha": raiz.get("Fecha").replace("T", " "), "lugar_expedicion": raiz.get("LugarExpedicion"),
        "forma_pago": raiz.get("FormaPago"), "metodo_pago": raiz.get("MetodoPago"),
        "metodo_pago_nombre": METODOS.get(raiz.get("MetodoPago"), ""),
        "moneda": raiz.get("Moneda"), "tipo_cambio": raiz.get("TipoCambio"), "exportacion": raiz.get("Exportacion"),
        "subtotal": dinero(raiz.get("SubTotal")), "total": dinero(raiz.get("Total")),
        "descuento": dinero(raiz.get("Descuento")) if raiz.get("Descuento") else None,
        "emisor": {"rfc": emisor.get("Rfc"), "nombre": emisor.get("Nombre"), "regimen": emisor.get("RegimenFiscal")},
        "receptor": {"rfc": receptor.get("Rfc"), "nombre": receptor.get("Nombre"),
                     "cp": receptor.get("DomicilioFiscalReceptor"), "regimen": receptor.get("RegimenFiscalReceptor"),
                     "uso": receptor.get("UsoCFDI")},
        "relacionados": None if relacionados is None else {
            "relacion": RELACIONES.get(relacionados.get("TipoRelacion"), relacionados.get("TipoRelacion")),
            "uuids": [r.get("UUID") for r in relacionados]},
        "conceptos": [{
            "clave": c.get("ClaveProdServ"), "codigo": c.get("NoIdentificacion"), "cantidad": c.get("Cantidad"),
            "unidad": c.get("ClaveUnidad"), "descripcion": c.get("Descripcion"),
            "valor_unitario": dinero(c.get("ValorUnitario")), "importe": dinero(c.get("Importe")),
            "objeto": OBJETOS.get(c.get("ObjetoImp"), c.get("ObjetoImp")),
            "impuestos": _impuestos(c.findall("cfdi:Impuestos/*/*", NS)),
        } for c in raiz.findall("cfdi:Conceptos/cfdi:Concepto", NS)],
        "traslados": _impuestos(raiz.findall("cfdi:Impuestos/cfdi:Traslados/cfdi:Traslado", NS)),
        "retenciones": _impuestos(raiz.findall("cfdi:Impuestos/cfdi:Retenciones/cfdi:Retencion", NS)),
        "pagos": [_pago(p) for p in raiz.findall("cfdi:Complemento/pago:Pagos/pago:Pago", NS)],
        "uuid": t.get("UUID"), "fecha_timbrado": t.get("FechaTimbrado").replace("T", " "),
        "certificado": raiz.get("NoCertificado"), "certificado_sat": t.get("NoCertificadoSAT"),
        "rfc_pac": t.get("RfcProvCertif"), "sello": sello, "sello_sat": t.get("SelloSAT"),
        "cadena": cadena_del_timbre(t), "simulado": t.get("RfcProvCertif") == RFC_PAC_SIMULADO,
        "url": url_verificacion(t.get("UUID"), emisor.get("Rfc"), receptor.get("Rfc"), raiz.get("Total"), sello),
    }
    pagado = sum((d(p.get("Monto")) for p in raiz.findall(".//pago:Pago", NS)), Decimal(0))
    datos["letra"] = en_letra(pagado) if tipo == "P" else en_letra(raiz.get("Total"), raiz.get("Moneda"))
    return datos


def _pago(p) -> dict:
    return {
        "fecha": p.get("FechaPago").split("T")[0], "forma_pago": p.get("FormaDePagoP"), "moneda": p.get("MonedaP"),
        "monto": dinero(p.get("Monto")), "operacion": p.get("NumOperacion"),
        "traslados": _impuestos(p.findall("pago:ImpuestosP/pago:TrasladosP/pago:TrasladoP", NS), "P"),
        "retenciones": _impuestos(p.findall("pago:ImpuestosP/pago:RetencionesP/pago:RetencionP", NS), "P"),
        "documentos": [{
            "uuid": doc.get("IdDocumento"), "folio": f"{doc.get('Serie') or ''} {doc.get('Folio') or ''}".strip(),
            "parcialidad": doc.get("NumParcialidad"), "saldo_anterior": dinero(doc.get("ImpSaldoAnt")),
            "pagado": dinero(doc.get("ImpPagado")), "saldo_insoluto": dinero(doc.get("ImpSaldoInsoluto")),
        } for doc in p.findall("pago:DoctoRelacionado", NS)],
    }


def cfdi_para_imprimir(doc) -> dict | None:
    """Para los Print Format: el CFDI de la factura o cobro con las descripciones del SAT. None si no está timbrado."""
    import frappe

    registro = frappe.db.get_value("Comprobante CFDI", doc.get("comprobante_cfdi"), ["xml", "estado"], as_dict=True) \
        if doc.get("comprobante_cfdi") else None
    if not registro or not registro.xml:
        return None
    datos = leer(frappe.get_doc("File", {"file_url": registro.xml}).get_content())

    def con_nombre(doctype, clave):
        nombre = frappe.db.get_value(doctype, clave, "descripcion", cache=True) if clave else None
        return f"{clave} {nombre}" if nombre else clave or ""

    for parte in ("emisor", "receptor"):
        datos[parte]["regimen"] = con_nombre("Regimen Fiscal SAT", datos[parte]["regimen"])
    datos["receptor"]["uso"] = con_nombre("Uso CFDI SAT", datos["receptor"]["uso"])
    datos["forma_pago"] = con_nombre("Forma Pago SAT", datos["forma_pago"])
    for c in datos["conceptos"]:
        c["unidad"] = con_nombre("Clave Unidad SAT", c["unidad"])
    for p in datos["pagos"]:
        p["forma_pago"] = con_nombre("Forma Pago SAT", p["forma_pago"])
    datos["estado"] = registro.estado
    datos["logo"] = _logo(doc.company)
    datos["qr"] = qr(datos["url"])
    return datos


def _logo(company) -> str | None:
    """Logo de la compañía como data URI; si no se puede leer, se imprime sin logo."""
    import frappe

    url = frappe.get_cached_value("Company", company, "company_logo")
    archivo = url and frappe.db.get_value("File", {"file_url": url})
    if not archivo:
        return None
    try:
        contenido = frappe.get_doc("File", archivo).get_content(encodings=[])
    except Exception:
        frappe.log_error(title=f"CFDI: no se pudo leer el logo de {company}")
        return None
    tipo = mimetypes.guess_type(url)[0] or "image/png"
    contenido = contenido.encode() if isinstance(contenido, str) else contenido
    return f"data:{tipo};base64,{base64.b64encode(contenido).decode()}"


def pdf(doc) -> bytes:
    import frappe
    from frappe.utils.pdf import get_pdf

    cuerpo = frappe.render_template("cfdi_mx/templates/cfdi_impreso.html", {"doc": doc})
    return get_pdf(f'<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"></head><body>{cuerpo}</body></html>', {
        "page-size": "Letter", "margin-top": "12mm", "margin-bottom": "12mm", "margin-left": "12mm",
        "margin-right": "12mm", "footer-right": "[page] / [topage]", "footer-font-size": "8"})


def descargar_pdf(doctype, name):
    """PDF del CFDI de una factura o cobro (whitelisted en timbrado.py)."""
    import frappe
    from frappe import _

    if doctype not in CON_CFDI:
        frappe.throw(_("{0} no tiene CFDI.").format(doctype))
    doc = frappe.get_doc(doctype, name)
    doc.check_permission("print")
    if doc.get("factura_global"):
        frappe.throw(_("{0} está en la factura global {1}: su CFDI se imprime desde ahí.").format(name, doc.factura_global))
    if not doc.uuid_cfdi:
        frappe.throw(_("{0} no está timbrado: no hay CFDI que imprimir.").format(name))
    frappe.local.response.update({"filename": f"{name} {doc.uuid_cfdi}.pdf", "filecontent": pdf(doc), "type": "pdf"})
