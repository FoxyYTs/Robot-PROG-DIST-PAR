# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Soporte frontal del carrito: ESP32-CAM arriba, HC-SR04 abajo, colgado del borde del acrílico (diseño C).
# Correr:  freecadcmd soporte_frontal.py   → soporte_frontal.FCStd (editable) y soporte_frontal.stl (listo para imprimir)
# Ejes del modelo (como va montado): x = derecha mirando el carrito de frente, y = hacia atrás (0 = cara frontal),
# z = arriba desde el piso. Medidas con calibrador del 27-nov-2026 (vault: Carcasa-Carrito-3D.md).
import math
import os

import FreeCAD as App
import Mesh
import Part

AQUI = os.path.dirname(os.path.abspath(__file__)) if '__file__' in globals() else os.getcwd()

# --- Medidas ---------------------------------------------------------------
HOLGURA = 0.3
PARED = 2.0                    # cara frontal
# Chasis
ACR_BAJO, ACR_GROSOR = 43.0, 2.4
ACR_TOPE = ACR_BAJO + ACR_GROSOR
BORDE = 21.0                   # borde frontal del acrílico (en el centro) detrás de la cara frontal
AGUJ_X, AGUJ_Y = 27.2, BORDE + 6.0   # agujeros libres: 54,4 entre centros, 4 mm del borde (+~2 por la curva)
AGUJ_D = 3.5
# HC-SR04 (RCWL-9610A)
US_W, US_H, US_T = 45.0, 20.0, 1.6
TR_D, TR_LARGO, TR_SEP, TR_Z = 16.0, 13.0, 25.5, 10.5
US_AGUJ_D, US_AGUJ_BORDE = 1.8, 1.3  # centro del agujero a 1,3 mm de cada borde
# ESP32-CAM
E_W, E_H, E_T = 27.0, 40.5, 0.8
LENTE_Z, LENTE_X, LENTE_ALTO = 30.0, 0.5, 8.0
FLASH_X, FLASH_Z, FLASH_LADO = 11.2, 11.0, 3.5   # LED blanco abajo a la derecha (foto a escala, 27-nov)
# Tornillería M3
TUERCA_CARAS, TUERCA_ALTO = 5.6, 2.6   # tuerca de 5,2 entre caras + holgura
OREJA_T = 4.0

# --- Posiciones derivadas ----------------------------------------------------
Z_SENSOR = 50.0 - TR_Z                         # centro de los transductores a 50 mm del piso
Y_SENSOR = PARED + 0.3 + TR_LARGO              # cara delantera del PCB del sensor
Z_ESP = Z_SENSOR + US_H + 1.5                  # borde inferior de la ESP32
Y_ESP = PARED + 0.3 + LENTE_ALTO               # cara delantera del PCB de la ESP32
Z_BASE = Z_SENSOR - 2.0
Z_TOPE = Z_ESP + E_H + 0.5
ANCHO = US_W / 2 + HOLGURA + 3.0               # media anchura exterior (costados de 3 mm)

doc = App.newDocument('SoporteFrontal')
V = App.Vector


def caja(nombre, x0, x1, y0, y1, z0, z1):
    o = doc.addObject('Part::Box', nombre)
    o.Length, o.Width, o.Height = x1 - x0, y1 - y0, z1 - z0
    o.Placement.Base = V(x0, y0, z0)
    return o


def cil_y(nombre, x, z, d, y0, y1):
    o = doc.addObject('Part::Cylinder', nombre)
    o.Radius, o.Height = d / 2, y1 - y0
    o.Placement = App.Placement(V(x, y0, z), App.Rotation(V(1, 0, 0), -90))
    return o


def cil_z(nombre, x, y, d, z0, z1):
    o = doc.addObject('Part::Cylinder', nombre)
    o.Radius, o.Height = d / 2, z1 - z0
    o.Placement.Base = V(x, y, z0)
    return o


def hexagono(nombre, x, y, caras, z0, z1):
    o = doc.addObject('Part::Prism', nombre)
    o.Polygon, o.Circumradius, o.Height = 6, caras / math.sqrt(3), z1 - z0
    o.Placement = App.Placement(V(x, y, z0), App.Rotation(V(0, 0, 1), 30))  # caras planas paralelas a y
    return o


def aleta(nombre, x0, x1):
    """Costado en el plano y-z: baja al sensor por delante del borde y sube en diagonal sobre el acrílico."""
    pts = [(2, Z_BASE), (BORDE - 0.5, Z_BASE), (BORDE - 0.5, ACR_TOPE), (BORDE + 14, ACR_TOPE),
           (BORDE + 14, ACR_TOPE + OREJA_T), (2, Z_SENSOR + US_H + 12)]
    poly = Part.makePolygon([V(x0, y, z) for y, z in pts] + [V(x0, pts[0][0], pts[0][1])])
    o = doc.addObject('Part::Feature', nombre)
    o.Shape = Part.Face(poly).extrude(V(x1 - x0, 0, 0))
    return o


solidos, huecos = [], []

# Cara frontal
solidos.append(caja('CaraFrontal', -ANCHO, ANCHO, 0, PARED, Z_BASE, Z_TOPE))
# Costados del sensor (también sostienen las orejas)
for s, lado in ((-1, 'Izq'), (1, 'Der')):
    x_in, x_out = s * (US_W / 2 + HOLGURA), s * ANCHO
    solidos.append(aleta(f'Costado{lado}', min(x_in, x_out), max(x_in, x_out)))
    # Oreja sobre el acrílico
    ox0, ox1 = sorted((s * (US_W / 2 + HOLGURA), s * (AGUJ_X + 6.5)))
    solidos.append(caja(f'Oreja{lado}', ox0, ox1, BORDE - 0.5, BORDE + 14, ACR_TOPE, ACR_TOPE + OREJA_T))
    # Refuerzo a 45° delante de la oreja: al imprimir acostada, la oreja no queda en voladizo
    xc, xf = s * ANCHO, s * (AGUJ_X + 6.5)
    tri = Part.makePolygon([V(xc, BORDE - 0.5 - abs(xf - xc), ACR_TOPE), V(xc, BORDE - 0.5, ACR_TOPE),
                            V(xf, BORDE - 0.5, ACR_TOPE), V(xc, BORDE - 0.5 - abs(xf - xc), ACR_TOPE)])
    refuerzo = doc.addObject('Part::Feature', f'RefuerzoOreja{lado}')
    refuerzo.Shape = Part.Face(tri).extrude(V(0, 0, OREJA_T))
    solidos.append(refuerzo)
    # Ranura M3 (±2 mm en y por la curva del borde) y hueco hexagonal de la tuerca, abierto por arriba
    for k, dy in enumerate((-2, 2)):
        huecos.append(cil_z(f'AgujeroM3{lado}{k}', s * AGUJ_X, AGUJ_Y + dy, AGUJ_D, ACR_TOPE - 1, ACR_TOPE + OREJA_T + 1))
        huecos.append(hexagono(f'Tuerca{lado}{k}', s * AGUJ_X, AGUJ_Y + dy, TUERCA_CARAS,
                               ACR_TOPE + OREJA_T - TUERCA_ALTO, ACR_TOPE + OREJA_T + 1))
    huecos.append(caja(f'RanuraM3{lado}', s * AGUJ_X - AGUJ_D / 2, s * AGUJ_X + AGUJ_D / 2, AGUJ_Y - 2, AGUJ_Y + 2,
                       ACR_TOPE - 1, ACR_TOPE + OREJA_T + 1))
    huecos.append(caja(f'RanuraTuerca{lado}', s * AGUJ_X - TUERCA_CARAS / 2, s * AGUJ_X + TUERCA_CARAS / 2,
                       AGUJ_Y - 2, AGUJ_Y + 2, ACR_TOPE + OREJA_T - TUERCA_ALTO, ACR_TOPE + OREJA_T + 1))
    # Postes del sensor con pasador de Ø1,4 para sus agujeros de Ø1,8
    px = s * (US_W / 2 - US_AGUJ_BORDE)
    for k, pz in enumerate((Z_SENSOR + US_AGUJ_BORDE, Z_SENSOR + US_H - US_AGUJ_BORDE)):
        solidos.append(cil_y(f'Poste{lado}{k}', px, pz, 3.0, PARED - 0.1, Y_SENSOR))
        solidos.append(cil_y(f'Pasador{lado}{k}', px, pz, 1.4, Y_SENSOR - 0.1, Y_SENSOR + US_T + 0.4))
    # Paredes de la ESP32: bloque con ranura (labio delantero desde x = ±12,6; trasero de 0,6 mm)
    bx0, bx1 = sorted((s * 12.6, s * (E_W / 2 + HOLGURA + 2.2)))
    solidos.append(caja(f'GuiaESP{lado}', bx0, bx1, PARED - 0.1, Y_ESP + E_T + 1.6, Z_ESP - 2, Z_TOPE))
    gx0, gx1 = sorted((s * 12.6, s * (E_W / 2 + HOLGURA)))       # hueco completo a la altura del PCB
    huecos.append(caja(f'RanuraESP{lado}', gx0, gx1, Y_ESP - 0.3, Y_ESP + E_T + 0.3, Z_ESP, Z_TOPE + 1))
    lx0, lx1 = sorted((s * 12.6, s * (E_W / 2 - 0.3)))
    huecos.append(caja(f'LibreDupontESP{lado}', lx0, lx1, Y_ESP + E_T + 0.3, Y_ESP + E_T + 2, Z_ESP, Z_TOPE + 1))

# Ventanas de la cara frontal
for s, lado in ((-1, 'Izq'), (1, 'Der')):
    huecos.append(cil_y(f'VentanaTransductor{lado}', s * TR_SEP / 2, Z_SENSOR + TR_Z, TR_D + 1.0, -1, PARED + 1))
lente = doc.addObject('Part::Cone', 'VentanaLente')     # Ø9 atrás → Ø13 adelante, para no tapar las esquinas
lente.Radius1, lente.Radius2, lente.Height = 4.5, 6.5, PARED + 0.2
lente.Placement = App.Placement(V(LENTE_X, PARED + 0.1, Z_ESP + LENTE_Z), App.Rotation(V(1, 0, 0), 90))
huecos.append(lente)
# Ventana del flash: túnel cuadrado desde la cara frontal hasta el LED (corta el labio de la ranura en ese tramo)
medio = FLASH_LADO / 2 + 1.0
huecos.append(caja('VentanaFlash', FLASH_X - medio, min(FLASH_X + medio, 13.2), -1, Y_ESP - 0.3,
                   Z_ESP + FLASH_Z - medio, Z_ESP + FLASH_Z + medio))

union = doc.addObject('Part::MultiFuse', 'Solidos'); union.Shapes = solidos
vacios = doc.addObject('Part::MultiFuse', 'Huecos'); vacios.Shapes = huecos
pieza = doc.addObject('Part::Cut', 'SoporteFrontal'); pieza.Base, pieza.Tool = union, vacios
doc.recompute()

forma = pieza.Shape.removeSplitter()
assert forma.isValid() and len(forma.Solids) == 1, f'{len(forma.Solids)} sólidos'
bb = forma.BoundBox
print(f'Volumen {forma.Volume / 1000:.1f} cm³ · caja {bb.XLength:.1f} × {bb.YLength:.1f} × {bb.ZLength:.1f} mm '
      f'(z de {bb.ZMin:.1f} a {bb.ZMax:.1f} sobre el piso)')

doc.saveAs(os.path.join(AQUI, 'soporte_frontal.FCStd'))
# Para imprimir: acostada sobre la cara frontal (y = 0 queda en la cama), sin soportes
impresion = forma.copy()
impresion.rotate(V(0, 0, 0), V(1, 0, 0), 90)
impresion.translate(V(0, 0, -impresion.BoundBox.ZMin))
malla = Mesh.Mesh(impresion.tessellate(0.05))
malla.write(os.path.join(AQUI, 'soporte_frontal.stl'))
print(f'STL: {malla.CountFacets} triángulos')
