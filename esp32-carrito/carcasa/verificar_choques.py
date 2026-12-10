# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Comprueba que las placas, cables y chasis no se crucen con el soporte (volumen común ≈ 0).
# Correr después de soporte_frontal.py:  freecadcmd verificar_choques.py
import os

import FreeCAD as App
import Part

AQUI = os.path.dirname(os.path.abspath(__file__)) if '__file__' in globals() else os.getcwd()
V = App.Vector
doc = App.openDocument(os.path.join(AQUI, 'soporte_frontal.FCStd'))
pieza = doc.getObject('SoporteFrontal').Shape

ZS, YS = 39.5, 2 + 0.3 + 13          # mismas cuentas que soporte_frontal.py
ZE, YE = ZS + 20 + 1.5, 2 + 0.3 + 8


def caja(x0, x1, y0, y1, z0, z1):
    return Part.makeBox(x1 - x0, y1 - y0, z1 - z0, V(x0, y0, z0))


def cil_y(x, z, r, y0, y1):
    return Part.makeCylinder(r, y1 - y0, V(x, y0, z), V(0, 1, 0))


componentes = {
    'PCB del HC-SR04': caja(-22.5, 22.5, YS, YS + 1.6, ZS, ZS + 20).cut(Part.makeCompound(
        [cil_y(sx * 21.2, ZS + dz, 0.9, YS - 1, YS + 3) for sx in (-1, 1) for dz in (1.3, 18.7)])),
    'Transductor izq.': cil_y(-12.75, ZS + 10.5, 8, YS - 13, YS),
    'Transductor der.': cil_y(12.75, ZS + 10.5, 8, YS - 13, YS),
    'Cristal del HC-SR04': caja(-5.5, 5.5, YS - 4.1, YS, ZS + 1, ZS + 5),
    'Dupont del sensor': caja(-5.1, 5.1, YS + 1.6, YS + 4.2, ZS + 20, ZS + 31),
    'PCB de la ESP32': caja(-13.5, 13.5, YE, YE + 0.8, ZE, ZE + 40.5),
    'Lente': cil_y(0.5, ZE + 30, 4, YE - 8, YE),
    'LED de flash': caja(11.2 - 1.75, 11.2 + 1.75, YE - 1, YE, ZE + 11 - 1.75, ZE + 11 + 1.75),
    'Haz del flash (LED → frente)': caja(11.2 - 1.75, 11.2 + 1.75, -1, YE - 1, ZE + 11 - 1.75, ZE + 11 + 1.75),
    'Vista de la lente (cilindro Ø8 al frente)': cil_y(0.5, ZE + 30, 4, -1, YE - 8),
    'Módulo de cámara': caja(-4, 5, YE - 3.5, YE, ZE + 25.5, ZE + 34.5),
    'Blindaje ESP-32S': caja(-9, 9, YE + 0.8, YE + 3.8, ZE + 12, ZE + 30),
    'Dupont ESP izq.': caja(-12.7, -10.2, YE + 0.8, YE + 25, ZE + 10, ZE + 31),
    'Dupont ESP der.': caja(10.2, 12.7, YE + 0.8, YE + 25, ZE + 10, ZE + 31),
    'Acrílico': caja(-60, 60, 21, 120, 43, 45.4),
    'Cabezas tornillos rueda': caja(-17.1, -11.5, 21 + 4.75, 21 + 10.25, 45.4, 47.4).fuse(
        caja(11.5, 17.1, 21 + 4.75, 21 + 10.25, 45.4, 47.4)),
    'Rueda loca (girada adelante)': caja(-6, 6, 21 - 8, 21 + 30, 0, 32),
}
mal = 0
for nombre, solido in componentes.items():
    comun = pieza.common(solido).Volume
    ok = comun < 0.01
    mal += not ok
    print(f"{'OK   ' if ok else 'CHOCA'} {nombre:32s} {comun:8.3f} mm³")
print('Sin choques' if not mal else f'{mal} choques')

# Recorrido de montaje (sin el chasis): la ESP32 baja desde arriba y el sensor entra empujado desde atrás.
# Se prueba cada 0,5 mm del camino, porque OCC no extruye sólidos.
def recorrido(claves, direccion, largo):
    peor = 0.0
    for i in range(int(largo / 0.5) + 1):
        for k in claves:
            s = componentes[k].copy()
            s.translate(direccion * (i * 0.5))
            peor = max(peor, pieza.common(s).Volume)
    return peor


for nombre, claves, d, largo in (
        ('ESP32 entrando desde arriba', ('PCB de la ESP32', 'Lente', 'Módulo de cámara', 'Blindaje ESP-32S'), V(0, 0, 1), 45),
        ('HC-SR04 entrando desde atrás', ('PCB del HC-SR04', 'Transductor izq.', 'Transductor der.', 'Cristal del HC-SR04'), V(0, 1, 0), 25)):
    comun = recorrido(claves, d, largo)
    mal += comun >= 0.01
    print(f"{'OK   ' if comun < 0.01 else 'CHOCA'} {nombre:32s} {comun:8.3f} mm³")
print('Montaje posible' if not mal else 'Revisar montaje')
