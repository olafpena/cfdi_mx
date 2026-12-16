"""CFDI tipo P con complemento para recepción de pagos 2.0 (sin Frappe).

Los impuestos de cada factura pagada se leen de su XML timbrado (`datos_factura`) y se
prorratean con lo pagado. Forma del diccionario de `construir`:

    {
        "folio": "ACC-PAY-2026-00001", "fecha": "2026-12-16T12:00:00", "lugar_expedicion": "64000",
        "emisor": {...}, "receptor": {...},                 # como en xml40; el uso CFDI siempre es CP01
        "relacionados": {...},                              # opcional, como en xml40
        "pago": {"fecha": "2026-12-16T12:00:00", "forma_pago": "03", "num_operacion": "SPEI 123"},
        "documentos": [{"factura": datos_factura(xml), "parcialidad": 1,
                        "saldo_anterior": 1160, "pagado": 500}],
    }

Solo pesos: MonedaP y MonedaDR son MXN y la equivalencia es 1.
"""

from collections import OrderedDict
from decimal import ROUND_HALF_UP, Decimal

from lxml import etree

from cfdi_mx.comprobante.xml40 import (
    ESQUEMA, ISR, IVA, IEPS, NS_CFDI, NS_XSI, d, importe, tasa, timbre_fiscal)

NS_PAGO = "http://www.sat.gob.mx/Pagos20"
ESQUEMA_PAGO = f"{NS_PAGO} http://www.sat.gob.mx/sitio_internet/cfd/Pagos/Pagos20.xsd"
NSMAP = {"cfdi": NS_CFDI, "pago20": NS_PAGO, "xsi": NS_XSI}

USO_PAGOS = "CP01"
MILLONESIMAS = Decimal("0.000001")
TASAS_IVA = {"0.160000": "IVA16", "0.080000": "IVA8", "0.000000": "IVA0"}
TOTAL_RETENCIONES = {IVA: "TotalRetencionesIVA", ISR: "TotalRetencionesISR", IEPS: "TotalRetencionesIEPS"}


def _seis(valor) -> Decimal:
    return d(valor).quantize(MILLONESIMAS, ROUND_HALF_UP)


def _e(padre, ns, nombre, **atributos):
    nodo = etree.SubElement(padre, f"{{{ns}}}{nombre}")
    for clave, valor in atributos.items():
        if valor not in (None, ""):
            nodo.set(clave, str(valor))
    return nodo


def datos_factura(xml: bytes | str) -> dict:
    """Folio fiscal, total e impuestos (base por impuesto, factor y tasa) de un CFDI timbrado."""
    raiz = etree.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    ns = {"cfdi": NS_CFDI}
    # De los conceptos: el resumen del comprobante no trae base ni tasa de las retenciones
    impuestos = {}
    for lista, ruta in (("traslados", "Traslados/cfdi:Traslado"), ("retenciones", "Retenciones/cfdi:Retencion")):
        bases = impuestos[lista] = OrderedDict()
        for t in raiz.findall(f"cfdi:Conceptos/cfdi:Concepto/cfdi:Impuestos/cfdi:{ruta}", ns):
            clave = (t.get("Impuesto"), t.get("TipoFactor"), t.get("TasaOCuota"))
            bases[clave] = bases.get(clave, Decimal(0)) + d(t.get("Base"))
    return {"uuid": timbre_fiscal(xml)["uuid"], "serie": raiz.get("Serie"), "folio": raiz.get("Folio"),
            "moneda": raiz.get("Moneda"), "total": d(raiz.get("Total")), **impuestos}


def calcular(comprobante: dict) -> dict:
    """Completa saldos e impuestos de cada documento, los del pago y los totales."""
    traslados, retenciones = OrderedDict(), OrderedDict()
    monto = Decimal(0)
    for doc in comprobante["documentos"]:
        factura = doc["factura"]
        doc["pagado"] = d(importe(doc["pagado"]))
        doc["saldo_anterior"] = d(importe(doc["saldo_anterior"]))
        doc["saldo_insoluto"] = doc["saldo_anterior"] - doc["pagado"]
        if doc["pagado"] <= 0 or doc["saldo_insoluto"] < 0:
            raise ValueError(f"El pago de {factura['folio']} ({doc['pagado']}) no cabe en su saldo "
                             f"({doc['saldo_anterior']}).")
        proporcion = doc["pagado"] / factura["total"]
        monto += doc["pagado"]
        for lista, suma in (("traslados", traslados), ("retenciones", retenciones)):
            doc[lista] = []
            for (impuesto, factor, tasa_o_cuota), base in factura[lista].items():
                base = _seis(base * proporcion)
                exento = factor == "Exento"
                monto_impuesto = None if exento else _seis(base * d(tasa_o_cuota))
                doc[lista].append({"impuesto": impuesto, "factor": factor, "base": base,
                                   "tasa": None if exento else tasa(tasa_o_cuota), "importe": monto_impuesto})
                clave = (impuesto, factor, None if exento else tasa(tasa_o_cuota))
                grupo = suma.setdefault(clave, {"base": Decimal(0), "importe": Decimal(0)})
                grupo["base"] += base
                grupo["importe"] += monto_impuesto or 0

    retenidos = OrderedDict()
    for (impuesto, _factor, _tasa), g in retenciones.items():
        retenidos[impuesto] = retenidos.get(impuesto, Decimal(0)) + g["importe"]
    totales = {TOTAL_RETENCIONES[i]: m for i, m in retenidos.items()}
    for (impuesto, factor, tasa_o_cuota), g in traslados.items():
        if impuesto != IVA:
            continue
        if factor == "Exento":
            totales["TotalTrasladosBaseIVAExento"] = g["base"]
        elif nombre := TASAS_IVA.get(tasa_o_cuota):
            totales[f"TotalTrasladosBase{nombre}"] = g["base"]
            totales[f"TotalTrasladosImpuesto{nombre}"] = g["importe"]
    totales["MontoTotalPagos"] = monto
    comprobante.update({"monto": monto, "traslados": traslados, "retenidos": retenidos, "totales": totales,
                        "total": Decimal(0)})
    return comprobante


def construir(comprobante: dict) -> etree._Element:
    """Elemento cfdi:Comprobante tipo P sin sellar."""
    c = calcular(comprobante)
    raiz = etree.Element(f"{{{NS_CFDI}}}Comprobante", nsmap=NSMAP)
    raiz.set(f"{{{NS_XSI}}}schemaLocation", f"{ESQUEMA} {ESQUEMA_PAGO}")
    # Valores fijos del CFDI de pago (Anexo 20): moneda XXX, importes en 0 y un concepto "Pago"
    for clave, valor in {"Version": "4.0", "Folio": c["folio"], "Fecha": c["fecha"], "SubTotal": "0",
                         "Moneda": "XXX", "Total": "0", "TipoDeComprobante": "P", "Exportacion": "01",
                         "LugarExpedicion": c["lugar_expedicion"]}.items():
        raiz.set(clave, valor)

    if c.get("relacionados") and c["relacionados"].get("uuids"):
        relacionados = _e(raiz, NS_CFDI, "CfdiRelacionados", TipoRelacion=c["relacionados"]["tipo_relacion"])
        for uuid in c["relacionados"]["uuids"]:
            _e(relacionados, NS_CFDI, "CfdiRelacionado", UUID=uuid)

    emisor, receptor = c["emisor"], c["receptor"]
    _e(raiz, NS_CFDI, "Emisor", Rfc=emisor["rfc"], Nombre=emisor["nombre"], RegimenFiscal=emisor["regimen_fiscal"])
    _e(raiz, NS_CFDI, "Receptor", Rfc=receptor["rfc"], Nombre=receptor["nombre"],
       DomicilioFiscalReceptor=receptor["domicilio_fiscal"], RegimenFiscalReceptor=receptor["regimen_fiscal"],
       UsoCFDI=USO_PAGOS)
    _e(_e(raiz, NS_CFDI, "Conceptos"), NS_CFDI, "Concepto", ClaveProdServ="84111506", Cantidad="1",
       ClaveUnidad="ACT", Descripcion="Pago", ValorUnitario="0", Importe="0", ObjetoImp="01")

    pagos = _e(_e(raiz, NS_CFDI, "Complemento"), NS_PAGO, "Pagos", Version="2.0")
    _e(pagos, NS_PAGO, "Totales", **{k: importe(v) for k, v in c["totales"].items()})
    p = c["pago"]
    pago = _e(pagos, NS_PAGO, "Pago", FechaPago=p["fecha"], FormaDePagoP=p["forma_pago"], MonedaP="MXN",
              TipoCambioP="1", Monto=importe(c["monto"]), NumOperacion=p.get("num_operacion"))

    for doc in c["documentos"]:
        f = doc["factura"]
        nodo = _e(pago, NS_PAGO, "DoctoRelacionado", IdDocumento=f["uuid"], Serie=f["serie"], Folio=f["folio"],
                  MonedaDR="MXN", EquivalenciaDR="1", NumParcialidad=doc["parcialidad"],
                  ImpSaldoAnt=importe(doc["saldo_anterior"]), ImpPagado=importe(doc["pagado"]),
                  ImpSaldoInsoluto=importe(doc["saldo_insoluto"]),
                  ObjetoImpDR="02" if doc["traslados"] or doc["retenciones"] else "01")
        if not (doc["traslados"] or doc["retenciones"]):
            continue
        impuestos = _e(nodo, NS_PAGO, "ImpuestosDR")
        for lista, grupo, hijo in (("retenciones", "RetencionesDR", "RetencionDR"),
                                   ("traslados", "TrasladosDR", "TrasladoDR")):
            if doc[lista]:
                padre = _e(impuestos, NS_PAGO, grupo)
                for t in doc[lista]:
                    _e(padre, NS_PAGO, hijo, BaseDR=t["base"], ImpuestoDR=t["impuesto"], TipoFactorDR=t["factor"],
                       TasaOCuotaDR=t["tasa"], ImporteDR=t["importe"])

    if c["traslados"] or c["retenidos"]:
        impuestos = _e(pago, NS_PAGO, "ImpuestosP")
        if c["retenidos"]:
            padre = _e(impuestos, NS_PAGO, "RetencionesP")
            for impuesto, monto in c["retenidos"].items():
                _e(padre, NS_PAGO, "RetencionP", ImpuestoP=impuesto, ImporteP=monto)
        if c["traslados"]:
            padre = _e(impuestos, NS_PAGO, "TrasladosP")
            for (impuesto, factor, tasa_o_cuota), g in c["traslados"].items():
                _e(padre, NS_PAGO, "TrasladoP", BaseP=g["base"], ImpuestoP=impuesto, TipoFactorP=factor,
                   TasaOCuotaP=tasa_o_cuota, ImporteP=None if factor == "Exento" else g["importe"])
    return raiz
