# CFDI México: facturación electrónica CFDI 4.0 para ERPNext

App de Frappe/ERPNext v16 que timbra las facturas (Sales Invoice) como CFDI 4.0.
Es independiente de la app `taller`: solo depende de `erpnext`.

> **Estado: en desarrollo.** Ya hay timbrado y cancelación de facturas de ingreso, notas de
> crédito y complementos de pago con un PAC **simulado** (sin validez fiscal). Falta un PAC
> real (ver *Pendiente*).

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

### Sello (CSD)

Con el CSD en el Emisor, facturas y complementos de pago salen sellados. Al guardar se revisa que
la llave abra y sea la del certificado, que sea un CSD (no la e.firma), que el RFC sea el del emisor
y que los archivos sean privados; al sellar, que esté vigente. El PAC Simulado funciona sin CSD,
y con CSD revisa que el sello corresponda al contenido.

Para practicar sin el CSD del SAT, uno autofirmado (sin validez; no se acepta en Producción):

```bash
bench --site <sitio> execute cfdi_mx.comprobante.csd_prueba.instalar --kwargs "{'company': '<Compañía>'}"
```

Cuando tengas el del SAT, reemplaza en el Emisor los dos archivos y la contraseña, y guarda.

La cadena original usa las XSLT del SAT, sin modificar, en `cfdi_mx/comprobante/xslt/`. Solo está
la del complemento de pagos: un CFDI con otro complemento no se sella (ver `comprobante/sello.py`).

## Uso

En la factura enviada: **CFDI → Timbrar** (o automático con *Timbrar al enviar* en el Emisor).
Queda un **Comprobante CFDI** con el XML timbrado y el UUID en la factura (pestaña CFDI).

Para cancelar: **CFDI → Cancelar CFDI** con el motivo del SAT (01 lleva el UUID que lo
sustituye). Mientras el CFDI esté vigente, ERPNext no deja cancelar la factura.

Las devoluciones (Sales Invoice con *Is Return*) se timbran como egreso (E), relacionadas (01)
con la factura original.

### Público en general

Cliente con RFC `XAXX010101000`: régimen (616), uso (S01; G02 en notas de crédito) y código postal (el de expedición) los fija
el SAT y se ponen solos. Su venta se timbra de una de dos formas:

- **Sola**: CFDI → Timbrar en la factura. Sale con el nombre del cliente, que no puede ser
  "PUBLICO EN GENERAL".
- **En una Factura Global CFDI** (diaria, semanal, quincenal o mensual): *Traer facturas del periodo*
  junta las que siguen sin timbrar; quita las que no vayan, envía y **CFDI → Timbrar**. Cada factura
  va como un concepto "Venta" con su folio, y recibe el estado y UUID de la global.

Solo entran facturas PUE, en pesos y sin devoluciones. *Timbrar al enviar* no aplica a estas ventas,
porque hay que decidir cómo se timbran. Para sacar una factura de una global timbrada, cancela el CFDI
de la global y después la global: todas sus facturas quedan sin timbrar.

**Devolución de una venta que ya va en una global timbrada**: la nota de crédito (*Create → Return / Credit Note* en la
factura, PUE, con la forma en que se devolvió el dinero) se timbra como cualquier otra, y sale como pide
el apéndice 2 de la guía de llenado del CFDI global: egreso a PUBLICO EN GENERAL con uso G02,
relacionado (01) con el UUID de la global, sin InformacionGlobal, y un concepto 84111506 con el folio de
la venta. Mientras tenga notas de crédito vigentes, el CFDI de la global no se puede cancelar.

### Complemento de pago

Cada cobro (Payment Entry) enviado que paga facturas **PPD** queda *Sin timbrar* y se timbra con
**CFDI → Timbrar complemento de pago** (CFDI tipo P, complemento de pagos 2.0).

- Los impuestos se leen del XML timbrado de cada factura y se prorratean con lo pagado.
- Parcialidad y saldos salen de los complementos vigentes y quedan en la tabla *Facturas pagadas*
  del Comprobante CFDI. Los cobros de una factura se timbran en orden de fecha.
- Mientras esté vigente, no se cancela el cobro ni el CFDI de sus facturas. Cancelado, el cobro se
  puede volver a timbrar.
- *Timbrar al enviar* solo aplica a facturas: el complemento siempre se timbra con el botón.
- Solo pesos (MXN). Un cobro anterior a la factura (anticipo) se timbra con un aviso.

### Representación impresa (PDF)

**CFDI → PDF** en la factura o el cobro timbrado: datos fiscales, conceptos o facturas pagadas,
total con letra, sellos, cadena original del timbre y el código QR de verificación del SAT. Todo
se lee del XML timbrado, no de la factura. Avisa si el CFDI está cancelado o si el timbre es simulado.
Usa el logo de la compañía (*Company Logo*), si lo tiene.

El mismo diseño está como formatos de impresión **CFDI Factura** y **CFDI Complemento de Pago**,
para imprimir o mandar por correo desde ERPNext. Se edita en `templates/cfdi_impreso.html`.

## Estructura

| Archivo | Qué hace |
|---|---|
| `campos.py` | Campos personalizados y estados del CFDI |
| `comprobante/xml40.py` | Diccionario → XML CFDI 4.0; impuestos por concepto y totales (sin Frappe) |
| `comprobante/sello.py` | CSD: número de certificado, cadena original (XSLT del SAT) y sello (sin Frappe) |
| `comprobante/datos.py` | Sales Invoice → diccionario; qué le falta para timbrar |
| `comprobante/datos_global.py` | Factura Global CFDI y notas de crédito de sus ventas → diccionario |
| `comprobante/pagos20.py` | Diccionario → XML del complemento de pagos 2.0 (sin Frappe) |
| `comprobante/datos_pago.py` | Payment Entry → diccionario; parcialidad, saldos y qué le falta |
| `comprobante/impresion.py` | XML timbrado → datos, QR y PDF de la representación impresa |
| `comprobante/csd_prueba.py` | CSD autofirmado para practicar |
| `pac/` | Interfaz `PAC` (timbrar, cancelar, estado) y el PAC Simulado |
| `timbrado.py` | Timbrar y cancelar (métodos de los botones) |
| `eventos.py` | doc_events: valida al enviar, timbra al enviar, bloquea la cancelación |
| `catalogos/` | Semilla e importación de catálogos del SAT |
| `workspace_sidebar/cfdi.json` | Barra lateral del módulo CFDI (se sincroniza en `migrate`) |

## Pruebas

Sin sitio ni Frappe (XML, totales, sello, PAC Simulado):

```bash
python -m unittest cfdi_mx.tests.test_comprobante cfdi_mx.tests.test_pagos20 cfdi_mx.tests.test_impresion
```

En el Docker de `starexpress`:

```bash
docker compose exec -w /home/frappe/frappe-bench/apps/cfdi_mx backend \
  /home/frappe/frappe-bench/env/bin/python -m unittest cfdi_mx.tests.test_comprobante cfdi_mx.tests.test_pagos20 cfdi_mx.tests.test_impresion
```

El flujo completo sobre un sitio (cobros, parcialidades, cancelaciones) lo prueba la regresión de
`taller` (caso `complemento_de_pago`).

## Pendiente

- **PAC real**: una subclase de `cfdi_mx.pac.base.PAC` y su opción en el campo `pac` del Emisor.
- Complementos de pago en otras monedas, y CFDI de anticipo.
- Impuestos por artículo (Item Tax Template) y tasas distintas de IVA por renglón.
- Consulta periódica del estado de las cancelaciones *en proceso*.
