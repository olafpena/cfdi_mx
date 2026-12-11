from cfdi_mx.pac.base import PAC, Cancelacion, ErrorPAC, Timbre
from cfdi_mx.pac.simulado import PACSimulado

# Nombre (opción del campo `pac` del Emisor CFDI) -> clase
PACS = {PACSimulado.nombre: PACSimulado}


def obtener(emisor) -> PAC:
    try:
        return PACS[emisor.pac](emisor)
    except KeyError:
        raise ErrorPAC(f"PAC desconocido: {emisor.pac}") from None


__all__ = ["PAC", "PACS", "Cancelacion", "ErrorPAC", "Timbre", "obtener"]
