"""Catálogos del SAT (Anexo 20).

Los chicos (régimen fiscal, uso CFDI, forma de pago y unas cuantas unidades) vienen en
semilla.json y se cargan al instalar. Los grandes (c_ClaveProdServ, ~52 mil claves, y
c_ClaveUnidad completo) se importan del catCFDI.xls del SAT: guarda la hoja como CSV
con las columnas de clave y descripción en las dos primeras posiciones y corre

    bench --site <sitio> execute cfdi_mx.catalogos.importar \
        --kwargs "{'doctype': 'Clave Producto SAT', 'ruta': '/ruta/c_ClaveProdServ.csv'}"

Las claves que ya existen se dejan como están.
"""

import csv
import json
from pathlib import Path

import frappe

SEMILLA = Path(__file__).parent / "semilla.json"
CATALOGOS = ("Regimen Fiscal SAT", "Uso CFDI SAT", "Forma Pago SAT", "Clave Unidad SAT", "Clave Producto SAT")


def cargar_semilla():
    for doctype, renglones in json.loads(SEMILLA.read_text(encoding="utf-8")).items():
        for renglon in renglones:
            if not frappe.db.exists(doctype, renglon["clave"]):
                frappe.get_doc({"doctype": doctype, **renglon}).insert(ignore_permissions=True)


def importar(doctype, ruta, encabezados=1):
    """Importa (clave, descripción) de un CSV. Devuelve cuántas claves nuevas entraron."""
    frappe.only_for("System Manager")
    if doctype not in CATALOGOS:
        frappe.throw(f"No es un catálogo SAT: {doctype}")
    existentes = set(frappe.get_all(doctype, pluck="name"))
    ahora, usuario = frappe.utils.now(), frappe.session.user
    nuevos = []
    with open(ruta, newline="", encoding="utf-8-sig") as f:
        for i, fila in enumerate(csv.reader(f)):
            if i < int(encabezados) or len(fila) < 2 or not fila[0].strip():
                continue
            clave, descripcion = fila[0].strip(), fila[1].strip()[:255]
            if clave in existentes:
                continue
            existentes.add(clave)
            nuevos.append((clave, clave, descripcion, 0, ahora, ahora, usuario, usuario))
    frappe.db.bulk_insert(doctype, ["name", "clave", "descripcion", "inactivo", "creation", "modified",
                                    "owner", "modified_by"], nuevos, chunk_size=5000)
    frappe.db.commit()
    return len(nuevos)
