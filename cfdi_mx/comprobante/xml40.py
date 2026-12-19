"""XML del CFDI 4.0 a partir de un diccionario (sin Frappe).

`cfdi_mx.comprobante.datos` arma el diccionario desde la Sales Invoice; aquí solo se
calculan los impuestos totales y se escribe el XML. Forma del diccionario:

    {
        "serie": "A", "folio": "ACC-SINV-2026-00001", "fecha": "2026-12-10T12:00:00",
        "forma_pago": "03", "metodo_pago": "PUE", "moneda": "MXN", "tipo_cambio": None,
        "tipo_comprobante": "I", "exportacion": "01", "lugar_expedicion": "64000",
        "emisor": {"rfc": ..., "nombre": ..., "regimen_fiscal": "601"},
        "receptor": {"rfc": ..., "nombre": ..., "domicilio_fiscal": "64000",
                     "regimen_fiscal": "612", "uso_cfdi": "G03"},
        "informacion_global": {"periodicidad": "01", "meses": "12", "anio": 2026},  # solo factura global
        "relacionados": {"tipo_relacion": "01", "uuids": [...]},        # opcional
        "conceptos": [{
            "clave_prod_serv": "01010101", "no_identificacion": "ART-1", "cantidad": 1,
            "clave_unidad": "E48", "unidad": "Servicio", "descripcion": "...",
            "valor_unitario": 100, "importe": 100, "descuento": 0, "objeto_imp": "02",
            "traslados": [{"impuesto": "002", "tipo_factor": "Tasa", "tasa_o_cuota": "0.16"}],
            "retenciones": [],
        }],
    }

El importe de cada impuesto es base × tasa redondeado a centavos, por concepto; los
totales del comprobante son la suma de los conceptos (así lo valida el SAT).
"""

from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal

from lxml import etree

NS_CFDI = "http://www.sat.gob.mx/cfd/4"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
ESQUEMA = "http://www.sat.gob.mx/cfd/4 http://www.sat.gob.mx/sitio_internet/cfd/4/cfdv40.xsd"
NSMAP = {"cfdi": NS_CFDI, "xsi": NS_XSI}

IVA, ISR, IEPS = "002", "001", "003"
CENTAVOS = Decimal("0.01")


def d(valor) -> Decimal:
    return valor if isinstance(valor, Decimal) else Decimal(str(valor or 0))


def importe(valor) -> str:
    return str(d(valor).quantize(CENTAVOS, ROUND_HALF_UP))


def tasa(valor) -> str:
    return str(d(valor).quantize(Decimal("0.000001"), ROUND_HALF_UP))


def cantidad(valor) -> str:
    texto = format(d(valor).quantize(Decimal("0.000001"), ROUND_HALF_UP).normalize(), "f")
    return texto


def _e(padre, nombre, **atributos):
    nodo = etree.SubElement(padre, f"{{{NS_CFDI}}}{nombre}") if padre is not None \
        else etree.Element(f"{{{NS_CFDI}}}{nombre}", nsmap=NSMAP)
    for clave, valor in atributos.items():
        if valor not in (None, ""):
            nodo.set(clave, str(valor))
    return nodo


def calcular(comprobante: dict) -> dict:
    """Completa importes de impuestos por concepto, subtotal, descuento, totales y total."""
    subtotal = descuento = Decimal(0)
    trasladados, retenidos = OrderedDict(), OrderedDict()
    for c in comprobante["conceptos"]:
        c["importe"] = d(c.get("importe") or d(c["cantidad"]) * d(c["valor_unitario"])).quantize(CENTAVOS, ROUND_HALF_UP)
        base = c["importe"] - d(c.get("descuento"))
        subtotal += c["importe"]
        descuento += d(c.get("descuento"))
        if c.get("objeto_imp", "02") != "02":
            c["traslados"], c["retenciones"] = [], []
        for t in c.get("traslados") or []:
            t.setdefault("tipo_factor", "Tasa")
            t["base"] = base
            t["importe"] = None if t["tipo_factor"] == "Exento" else \
                (base * d(t["tasa_o_cuota"])).quantize(CENTAVOS, ROUND_HALF_UP)
            grupo = trasladados.setdefault((t["impuesto"], t["tipo_factor"], tasa(t.get("tasa_o_cuota"))),
                                           {"base": Decimal(0), "importe": Decimal(0)})
            grupo["base"] += base
            grupo["importe"] += t["importe"] or 0
        for r in c.get("retenciones") or []:
            r.setdefault("tipo_factor", "Tasa")
            r["base"] = base
            r["importe"] = (base * d(r["tasa_o_cuota"])).quantize(CENTAVOS, ROUND_HALF_UP)
            retenidos[r["impuesto"]] = retenidos.get(r["impuesto"], Decimal(0)) + r["importe"]

    total_trasladados = sum((g["importe"] for (_, factor, _), g in trasladados.items() if factor != "Exento"), Decimal(0))
    total_retenidos = sum(retenidos.values(), Decimal(0))
    comprobante.update({
        "subtotal": subtotal,
        "descuento": descuento,
        "trasladados": trasladados,
        "retenidos": retenidos,
        "total_trasladados": total_trasladados if trasladados else None,
        "total_retenidos": total_retenidos if retenidos else None,
        "total": subtotal - descuento + total_trasladados - total_retenidos,
    })
    return comprobante


def construir(comprobante: dict) -> etree._Element:
    """Elemento cfdi:Comprobante sin sellar (sello.sellar_comprobante lo sella)."""
    c = calcular(comprobante)
    raiz = _e(None, "Comprobante",
              Version="4.0", Serie=c.get("serie"), Folio=c.get("folio"), Fecha=c["fecha"],
              FormaPago=c.get("forma_pago"), NoCertificado=c.get("no_certificado"),
              SubTotal=importe(c["subtotal"]),
              Descuento=importe(c["descuento"]) if c["descuento"] else None,
              Moneda=c.get("moneda", "MXN"),
              TipoCambio=tasa(c["tipo_cambio"]) if c.get("tipo_cambio") and c.get("moneda") != "MXN" else None,
              Total=importe(c["total"]), TipoDeComprobante=c.get("tipo_comprobante", "I"),
              Exportacion=c.get("exportacion", "01"), MetodoPago=c.get("metodo_pago"),
              LugarExpedicion=c["lugar_expedicion"])
    raiz.set(f"{{{NS_XSI}}}schemaLocation", ESQUEMA)

    if g := c.get("informacion_global"):
        _e(raiz, "InformacionGlobal", Periodicidad=g["periodicidad"], Meses=g["meses"], **{"Año": g["anio"]})

    if c.get("relacionados") and c["relacionados"].get("uuids"):
        relacionados = _e(raiz, "CfdiRelacionados", TipoRelacion=c["relacionados"]["tipo_relacion"])
        for uuid in c["relacionados"]["uuids"]:
            _e(relacionados, "CfdiRelacionado", UUID=uuid)

    emisor, receptor = c["emisor"], c["receptor"]
    _e(raiz, "Emisor", Rfc=emisor["rfc"], Nombre=emisor["nombre"], RegimenFiscal=emisor["regimen_fiscal"])
    _e(raiz, "Receptor", Rfc=receptor["rfc"], Nombre=receptor["nombre"],
       DomicilioFiscalReceptor=receptor["domicilio_fiscal"], RegimenFiscalReceptor=receptor["regimen_fiscal"],
       UsoCFDI=receptor["uso_cfdi"])

    conceptos = _e(raiz, "Conceptos")
    for con in c["conceptos"]:
        nodo = _e(conceptos, "Concepto",
                  ClaveProdServ=con["clave_prod_serv"], NoIdentificacion=con.get("no_identificacion"),
                  Cantidad=cantidad(con["cantidad"]), ClaveUnidad=con["clave_unidad"], Unidad=con.get("unidad"),
                  Descripcion=con["descripcion"], ValorUnitario=importe(con["valor_unitario"]),
                  Importe=importe(con["importe"]),
                  Descuento=importe(con["descuento"]) if d(con.get("descuento")) else None,
                  ObjetoImp=con.get("objeto_imp", "02"))
        if con.get("traslados") or con.get("retenciones"):
            impuestos = _e(nodo, "Impuestos")
            if con.get("traslados"):
                traslados = _e(impuestos, "Traslados")
                for t in con["traslados"]:
                    exento = t["tipo_factor"] == "Exento"
                    _e(traslados, "Traslado", Base=importe(t["base"]), Impuesto=t["impuesto"],
                       TipoFactor=t["tipo_factor"], TasaOCuota=None if exento else tasa(t["tasa_o_cuota"]),
                       Importe=None if exento else importe(t["importe"]))
            if con.get("retenciones"):
                retenciones = _e(impuestos, "Retenciones")
                for r in con["retenciones"]:
                    _e(retenciones, "Retencion", Base=importe(r["base"]), Impuesto=r["impuesto"],
                       TipoFactor=r["tipo_factor"], TasaOCuota=tasa(r["tasa_o_cuota"]), Importe=importe(r["importe"]))

    if c["trasladados"] or c["retenidos"]:
        impuestos = _e(raiz, "Impuestos",
                       TotalImpuestosRetenidos=importe(c["total_retenidos"]) if c["retenidos"] else None,
                       TotalImpuestosTrasladados=importe(c["total_trasladados"])
                       if any(factor != "Exento" for (_, factor, _) in c["trasladados"]) else None)
        if c["retenidos"]:
            retenciones = _e(impuestos, "Retenciones")
            for impuesto, monto in c["retenidos"].items():
                _e(retenciones, "Retencion", Impuesto=impuesto, Importe=importe(monto))
        if c["trasladados"]:
            traslados = _e(impuestos, "Traslados")
            for (impuesto, factor, tasa_o_cuota), g in c["trasladados"].items():
                exento = factor == "Exento"
                _e(traslados, "Traslado", Base=importe(g["base"]), Impuesto=impuesto, TipoFactor=factor,
                   TasaOCuota=None if exento else tasa_o_cuota, Importe=None if exento else importe(g["importe"]))
    return raiz


def a_bytes(comprobante: etree._Element) -> bytes:
    return etree.tostring(comprobante, xml_declaration=True, encoding="UTF-8")


def timbre_fiscal(xml: bytes | str) -> dict:
    """UUID y FechaTimbrado del TimbreFiscalDigital de un CFDI timbrado (File.get_content da str)."""
    raiz = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    tfd = raiz.find(".//{http://www.sat.gob.mx/TimbreFiscalDigital}TimbreFiscalDigital")
    if tfd is None:
        raise ValueError("El XML no trae TimbreFiscalDigital.")
    return {"uuid": tfd.get("UUID"), "fecha_timbrado": tfd.get("FechaTimbrado")}
