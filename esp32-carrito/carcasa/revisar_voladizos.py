# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Busca caras que miran hacia abajo y no están en la cama, con la pieza en la orientación de impresión del STL.
import os

import FreeCAD as App
import Mesh

AQUI = os.path.dirname(os.path.abspath(__file__)) if '__file__' in globals() else os.getcwd()
malla = Mesh.Mesh(os.path.join(AQUI, 'soporte_frontal.stl'))
grupos = {}
for f in malla.Facets:
    n = f.Normal
    zmin = min(p[2] for p in f.Points)
    if n.z < -0.71 and zmin > 0.2:           # más de 45° hacia abajo y fuera de la cama
        c = f.Points
        clave = (round(sum(p[0] for p in c) / 3 / 5) * 5, round(zmin, 0))
        grupos[clave] = grupos.get(clave, 0) + f.Area
total = sum(grupos.values())
for (x, z), a in sorted(grupos.items(), key=lambda kv: -kv[1])[:12]:
    print(f'  x≈{x:5.0f}  z={z:5.1f} mm  área {a:6.1f} mm²')
print(f'Voladizos >45°: {total:.1f} mm² en total')
