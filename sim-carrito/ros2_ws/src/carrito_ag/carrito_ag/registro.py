# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Historial de eventos del AG en MongoDB. Si Mongo no está, se pierde el historial pero el robot sigue."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from pymongo import DESCENDING, MongoClient


class Registro:
    def __init__(self, url=None, log=None):
        url = url or os.environ.get('MONGO_URL', 'mongodb://127.0.0.1:27017')
        self.eventos = MongoClient(url, serverSelectionTimeoutMS=500, tz_aware=True)['carrito']['eventos']
        self.hilo = ThreadPoolExecutor(max_workers=1)  # escribe en orden, sin bloquear al árbitro
        self.log = log
        self.fallando = False

    def guardar(self, tipo, datos):
        self.hilo.submit(self._guardar, {'ts': datetime.now(timezone.utc), 'tipo': tipo, 'datos': datos})

    def _guardar(self, doc):
        try:
            self.eventos.insert_one(doc)
            self.fallando = False
        except Exception as e:
            if not self.fallando and self.log:
                self.log.warn(f'Mongo no disponible, no se guarda el historial: {e}')
            self.fallando = True

    def historial(self, limite=20):
        try:
            docs = self.eventos.find({}, {'_id': 0}).sort('ts', DESCENDING).limit(min(max(limite, 1), 200))
            return [{**d, 'ts': d['ts'].isoformat()} for d in docs]
        except Exception:
            return []
