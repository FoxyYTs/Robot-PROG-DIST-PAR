# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Boceto C: soporte colgado del borde frontal del chasis (fotos de José del 26-nov). Medidas estimadas.
import math, sys
from PIL import Image, ImageDraw, ImageFont
from render import box, cyl_y, cuna, agujeros, ranuras_xy, esp32, hcsr04_pines_arriba, dupont_sensor, render, PLA, METAL, FONDO

ACRIL = (175, 205, 225)
PISO, BAJO_PLACA, GROSOR = 0, 45.5, 2.5      # medido 26-nov: cara inferior a ~45,5 mm del piso
TOPE = BAJO_PLACA + GROSOR
BORDE = 21                                   # borde frontal del acrílico, 21 mm detrás de la cara frontal


def cyl_x(cy, cz, r, x0, x1, c, n=24):
    return [tuple((p[1], p[0], p[2]) for p in tri[:3]) + tri[3:] for tri in cyl_y(cy, cz, r, x0, x1, c, n)]


def diseno_C():
    zS = 40                                  # borde inferior del HC-SR04: centro de los transductores a ~50 mm del piso
    zE = zS + 20.5                           # la ESP32 justo encima del sensor
    H = zE + 40.8; lz = zE + 28
    t = box(-25, 25, 0, 2, zS - 2, H, PLA, agujeros([(-13, zS + 10, 8.5), (13, zS + 10, 8.5), (0, lz, 5.5)]))
    # pestaña sobre el acrílico, unida a la pieza por los costados; el sensor y sus dupont quedan delante del borde
    # dos orejas sobre el acrílico (el centro queda libre por las cabezas de los tornillos de la rueda en ±15 mm)
    for s in (-1, 1):
        t += box(s * 21, s * 34, BORDE - 1, BORDE + 16, TOPE, TOPE + 3, PLA,
                 lambda p, s=s: (p[0] - s * 27.5) ** 2 + (p[1] - (BORDE + 8)) ** 2 < 1.7 ** 2)
    for s in (-1, 1):
        t += box(s * 12.5, s * 15.8, 2, 12.2, zE - 2, H, PLA)           # ranuras de la ESP32
        t += box(s * 23, s * 26, 2, BORDE + 1, zS - 2, zS + 20, PLA)    # costados: guían el sensor y sostienen la pestaña
        t += cuna(s * 24.5 - 1.5, s * 24.5 + 1.5, BORDE, BORDE + 16, TOPE + 3, TOPE + 16, PLA)
        for zp in (zS + 2, zS + 18):
            t += cyl_y(s * 20.5, zp, 2, 2, 14.5, PLA, 16)
    t += esp32(zE, 9.5, lz)
    t += hcsr04_pines_arriba(zS, 14.5)
    t += box(-5.5, 5.5, 11, 14.5, zS + 1, zS + 5, METAL)
    t += dupont_sensor(16.1, zS + 20)
    # chasis y rueda loca (contexto)
    t += box(-60, 60, BORDE, 130, BAJO_PLACA, TOPE, ACRIL)
    for x in (-27.5, 27.5):                                             # tornillos M3 de las orejas
        t += box(x - 2.7, x + 2.7, BORDE + 5.3, BORDE + 10.7, TOPE + 3, TOPE + 5, METAL)
    for x in (-15, 15):                                                 # cabezas de los tornillos de la rueda
        t += box(x - 2.7, x + 2.7, BORDE + 3.3, BORDE + 8.7, TOPE, TOPE + 2, METAL)
    piv = BORDE + 15
    t += box(-15, 15, piv - 15, piv + 15, BAJO_PLACA - 14, BAJO_PLACA - 12, METAL)   # placa de la rueda
    t += cyl_x(piv - 11.5, 11.5, 11.5, -6, 6, (235, 235, 235))         # rueda girada hacia adelante (peor caso)
    t += box(-60, 60, -40, 140, PISO - 1, PISO, (205, 190, 170))      # piso
    return t


def hoja(tris, salida):
    f = ImageFont.truetype('/usr/share/fonts/noto/NotoSans-Regular.ttf', 22)
    fs = ImageFont.truetype('/usr/share/fonts/noto/NotoSans-Regular.ttf', 15)
    v1 = render(tris, math.radians(-35), math.radians(18), esc=3.8, cz=60)
    v2 = render(tris, math.radians(-90), math.radians(0), esc=3.8, cz=60)
    out = Image.new('RGB', (1140, 650), FONDO); out.paste(v1, (10, 70)); out.paste(v2, (570, 70))
    d = ImageDraw.Draw(out)
    d.text((20, 12), 'Diseño C (colgado del borde frontal)', fill=(20, 20, 20), font=f)
    d.text((20, 42), 'Medidas del 26-nov: acrílico a 45,5 mm. Transductores a ~50 mm, lente a ~88 mm; dos orejas M3 en los agujeros a ±27,5 mm.', fill=(70, 70, 70), font=fs)
    d.text((240, 625), 'Frente', fill=(70, 70, 70), font=fs); d.text((800, 625), 'Lado', fill=(70, 70, 70), font=fs)
    out.save(salida)


hoja(diseno_C(), sys.argv[1] + '/diseno_C.png')
