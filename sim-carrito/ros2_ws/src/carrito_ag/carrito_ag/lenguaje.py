# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Subgrafo de lenguaje (LLM): interpreta frases del usuario. No mueve nada; el AG decide qué hacer con la intención."""
import os
import time
from typing import Optional

import strawberry

from carrito_ag.llm import interpretar
from carrito_ag.web import servir


@strawberry.type
class Interpretacion:
    tipo: str
    accion: Optional[str]
    segundos: float
    objetivo: Optional[str]
    razon: str
    apariencia: Optional[str] = None  # solo misiones de objeto: pista visual para el VLM


def crear_schema(api_key):
    @strawberry.type
    class Query:
        @strawberry.field(description='Frase en lenguaje natural → intención de una lista cerrada (ALTO si algo falla)')
        def interpretar(self, texto: str) -> Interpretacion:
            if not texto.strip() or len(texto) > 300:
                raise ValueError('texto vacío o de más de 300 caracteres')
            return Interpretacion(**interpretar(texto, api_key))

    return strawberry.federation.Schema(Query)


def main(args=None):
    api_key = os.environ.get('GROQ_API_KEY', '')
    if not api_key:
        print('Sin GROQ_API_KEY: todas las interpretaciones darán ALTO', flush=True)
    servir(crear_schema(api_key), 'Subgrafo lenguaje (LLM)', 'LENGUAJE_PORT', 8001)
    while True:  # el servidor corre en su hilo; este proceso no tiene nada más que hacer
        time.sleep(3600)
