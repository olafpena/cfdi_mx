"""CSD autofirmado para practicar el sellado sin el certificado del SAT. Sin validez fiscal.

    bench --site <sitio> execute cfdi_mx.comprobante.csd_prueba.instalar --kwargs "{'company': '<Compañía>'}"

Tiene la forma de los del SAT (número de 20 dígitos en ASCII, RFC del titular, sucursal, llave
PKCS#8 cifrada). El Emisor CFDI no lo acepta en ambiente Producción.
"""

import datetime
import secrets

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

NO_CERTIFICADO = "99999999999999999999"


def generar(rfc, nombre, dias=365, no_certificado=NO_CERTIFICADO, sucursal="PRUEBA", desde=None):
    """(cer, key, contraseña) en DER."""
    llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    contrasena = secrets.token_urlsafe(16)
    atributos = [(NameOID.COMMON_NAME, f"PRUEBA SIN VALIDEZ FISCAL {nombre}"[:64]), (NameOID.X500_UNIQUE_IDENTIFIER, rfc)]
    if sucursal:
        atributos.append((NameOID.ORGANIZATIONAL_UNIT_NAME, sucursal))
    sujeto = x509.Name([x509.NameAttribute(oid, valor) for oid, valor in atributos])
    desde = desde or datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    certificado = (x509.CertificateBuilder().subject_name(sujeto).issuer_name(sujeto).public_key(llave.public_key())
                   .serial_number(int(no_certificado.encode().hex(), 16))
                   .not_valid_before(desde).not_valid_after(desde + datetime.timedelta(days=dias))
                   .sign(llave, hashes.SHA256()))
    return (certificado.public_bytes(serialization.Encoding.DER),
            llave.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(contrasena.encode())), contrasena)


def instalar(company):
    """Genera un CSD de prueba y lo pone en el Emisor CFDI de la compañía. No reemplaza uno que ya exista."""
    import frappe
    from frappe import _

    frappe.only_for("System Manager")
    emisor = frappe.get_doc("Emisor CFDI", {"company": company})
    if emisor.ambiente == "Producción":
        frappe.throw(_("El CSD de prueba no se usa en ambiente Producción."))
    if emisor.certificado or emisor.llave:
        frappe.throw(_("El emisor ya tiene un CSD ({0}). Quítalo primero si quieres uno de prueba.").format(
            emisor.no_certificado or emisor.certificado))
    cer, key, contrasena = generar(emisor.rfc, emisor.nombre_fiscal)
    for campo, nombre, contenido in (("certificado", "CSD_PRUEBA.cer", cer), ("llave", "CSD_PRUEBA.key", key)):
        emisor.set(campo, frappe.get_doc({
            "doctype": "File", "file_name": nombre, "content": contenido, "is_private": 1,
            "attached_to_doctype": emisor.doctype, "attached_to_name": emisor.name, "attached_to_field": campo,
        }).insert(ignore_permissions=True).file_url)
    emisor.contrasena_llave = contrasena
    emisor.save()
    return emisor.no_certificado
