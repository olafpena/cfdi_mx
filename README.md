# CFDI México: facturación electrónica CFDI 4.0 para ERPNext

App de Frappe/ERPNext v16 que timbra las facturas (Sales Invoice) como CFDI 4.0.
Es independiente de la app `taller`: solo depende de `erpnext`.

> **Estado: esqueleto.** Ya hay timbrado y cancelación de facturas de ingreso y notas de
> crédito con un PAC **simulado** (sin validez fiscal). Falta un PAC real, el complemento de
> pago y la factura global (ver *Pendiente*).

## Instalación

```bash
bench get-app <url del repo cfdi_mx>
bench --site <sitio> install-app cfdi_mx
```

En el entorno Docker del repo `starexpress`, la app se monta desde `../cfdi_mx`
(`CFDI_APP_PATH`) y `create-site` la instala.

`after_install` (y el patch `v0_1.instalar` en sitios existentes) corre `cfdi_mx.instalacion.instalar`:

- Campos fiscales en Customer, Item, UOM, Mode of Payment, Payment Entry y Sales Invoice (`cfdi_mx/campos.py`).
- Catálogos chicos del SAT: régimen fiscal, uso CFDI, forma de pago y unidades comunes (`catalogos/semilla.json`).
- Forma de pago SAT de los Mode of Payment de ERPNext y clave SAT de las unidades comunes.

## Configuración

1. **Emisor CFDI** (uno por compañía): nombre fiscal, régimen, CP de expedición, serie, CSD
   (.cer, .key y contraseña), PAC y ambiente, y las cuentas de impuestos (IVA trasladado,
   IVA retenido, ISR retenido). Marca *Activo*: sin eso la app no toca las facturas de esa compañía.
2. **Clientes**: RFC (Tax ID), nombre fiscal sin régimen societario, régimen fiscal, CP fiscal
   y uso CFDI predeterminado.
3. **Artículos**: clave producto/servicio SAT y objeto de impuesto (pestaña Tax).
   **Unidades (UOM)**: clave unidad SAT.
4. Catálogos grandes (c_ClaveProdServ, c_ClaveUnidad completo): ver `cfdi_mx/catalogos/__init__.py`.
5. Para sellar, la XSLT de la cadena original del SAT en `cfdi_mx/comprobante/xslt/`
   (ver `cfdi_mx/comprobante/sello.py`). El PAC Simulado funciona sin CSD ni XSLT.

## Uso

En la factura enviada: **CFDI → Timbrar** (o automático con *Timbrar al enviar* en el Emisor).
Queda un **Comprobante CFDI** con el XML timbrado y el UUID en la factura (pestaña CFDI).

Para cancelar: **CFDI → Cancelar CFDI** con el motivo del SAT (01 lleva el UUID que lo
sustituye). Mientras el CFDI esté vigente, ERPNext no deja cancelar la factura.

Las devoluciones (Sales Invoice con *Is Return*) se timbran como egreso (E), relacionadas (01)
con la factura original.

## Estructura

| Archivo | Qué hace |
|---|---|
| `campos.py` | Campos personalizados y estados del CFDI |
| `comprobante/xml40.py` | Diccionario → XML CFDI 4.0; impuestos por concepto y totales (sin Frappe) |
| `comprobante/sello.py` | CSD: número de certificado, cadena original (XSLT del SAT) y sello (sin Frappe) |
| `comprobante/datos.py` | Sales Invoice → diccionario; qué le falta para timbrar |
| `pac/` | Interfaz `PAC` (timbrar, cancelar, estado) y el PAC Simulado |
| `timbrado.py` | Timbrar y cancelar (métodos de los botones) |
| `eventos.py` | doc_events: valida al enviar, timbra al enviar, bloquea la cancelación |
| `catalogos/` | Semilla e importación de catálogos del SAT |

## Pruebas

Sin sitio ni Frappe (XML, totales, sello, PAC Simulado):

```bash
python -m unittest cfdi_mx.tests.test_comprobante
```

En el Docker de `starexpress`:

```bash
docker compose exec -w /home/frappe/frappe-bench/apps/cfdi_mx backend \
  /home/frappe/frappe-bench/env/bin/python -m unittest cfdi_mx.tests.test_comprobante
```

## Pendiente

- **PAC real**: una subclase de `cfdi_mx.pac.base.PAC` y su opción en el campo `pac` del Emisor.
- **Complemento de pago 2.0** (CFDI tipo P) por cada cobro de facturas PPD (`eventos.validar_pago`).
- **Público en general y factura global** (XAXX010101000, InformacionGlobal).
- Impuestos por artículo (Item Tax Template) y tasas distintas de IVA por renglón.
- Representación impresa (Print Format con QR y cadena del timbre).
- Consulta periódica del estado de las cancelaciones *en proceso*.
