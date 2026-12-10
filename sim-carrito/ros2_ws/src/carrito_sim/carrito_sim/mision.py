# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Con con_ag:=true el piloto solo trabaja cuando el AG lo elige por /ag/mision; sin él, siempre (evaluaciones)."""
import json

from std_msgs.msg import String


class Mision:
    def __init__(self, nodo, estrategia):
        nodo.declare_parameter('con_ag', False)
        self.estrategia = estrategia
        self.con_ag = nodo.get_parameter('con_ag').value
        self.activa = not self.con_ag
        self.texto = None  # descripción de la misión que manda el AG
        if self.con_ag:
            nodo.create_subscription(String, 'ag/mision', self.cbk, 10)

    def cbk(self, msg):
        try:
            d = json.loads(msg.data)
        except json.JSONDecodeError:
            d = {}
        self.activa = d.get('estrategia') == self.estrategia
        self.texto = d.get('mision')
