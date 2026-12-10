# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Boceto 3D de las dos carcasas (cajas y cilindros, z-buffer propio). Unidades: mm.
# x = derecha, y = hacia atrás (0 = cara frontal), z = arriba.
import math, sys
from PIL import Image, ImageDraw, ImageFont

PLA = (235, 140, 40); PCB_ESP = (30, 30, 30); PCB_US = (40, 90, 190); METAL = (190, 190, 195)
NEGRO = (15, 15, 15); ORO = (210, 170, 60); FONDO = (250, 250, 250)
DUPONT = [(200, 40, 40), (240, 140, 0), (230, 210, 30), (40, 160, 60), (40, 90, 220), (140, 60, 200), (240, 240, 240), (60, 60, 60)]


def box(x0, x1, y0, y1, z0, z1, c, mask=None):
    v = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    caras = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return [(v[a], v[b], v[cc], c, mask) for a, b, cc, d in caras for a, b, cc in ((a, b, cc), (a, cc, d))]


def cyl_y(cx, cz, r, y0, y1, c, n=28):
    t = []
    for i in range(n):
        a1, a2 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        p1 = (cx + r * math.cos(a1), cz + r * math.sin(a1)); p2 = (cx + r * math.cos(a2), cz + r * math.sin(a2))
        A, B = (p1[0], y0, p1[1]), (p2[0], y0, p2[1]); C, D = (p2[0], y1, p2[1]), (p1[0], y1, p1[1])
        t += [(A, B, C, c, None), (A, C, D, c, None), ((cx, y0, cz), A, B, c, None), ((cx, y1, cz), D, C, c, None)]
    return t


def cuna(x0, x1, y0, y1, z0, z1, c):  # refuerzo triangular en el plano y-z
    t = []
    for x in (x0, x1):
        t.append(((x, y0, z0), (x, y1, z0), (x, y0, z1), c, None))
    a, b, cc = (y0, z0), (y1, z0), (y0, z1)
    for p, q in ((a, b), (b, cc), (cc, a)):
        P0, P1, Q0, Q1 = (x0, p[0], p[1]), (x1, p[0], p[1]), (x0, q[0], q[1]), (x1, q[0], q[1])
        t += [(P0, P1, Q1, c, None), (P0, Q1, Q0, c, None)]
    return t


def agujeros(circ, ranuras=()):
    def m(p):
        x, y, z = p
        for cx, cz, r in circ:
            if (x - cx) ** 2 + (z - cz) ** 2 < r * r: return True
        return False
    return m


def ranuras_xy(lista):
    def m(p):
        x, y, z = p
        return any(abs(x - cx) < w / 2 and y0 < y < y1 for cx, w, y0, y1 in lista)
    return m


def dupont_fila(xs, y0, y1, z0, z1, eje, colores):
    t = []
    for i, x in enumerate(xs):
        c = colores[i % len(colores)]
        if eje == 'y':
            t += box(x - 1.2, x + 1.2, y0, y1, z0, z1, NEGRO)
            t += box(x - 0.6, x + 0.6, y1, y1 + 8, (z0 + z1) / 2 - 0.6, (z0 + z1) / 2 + 0.6, c)
        else:
            t += box(x - 1.2, x + 1.2, y0, y1, z0, z1, NEGRO)
            t += box(x - 0.6, x + 0.6, (y0 + y1) / 2 - 0.6, (y0 + y1) / 2 + 0.6, z1, z1 + 10, c)
    return t


def esp32(z0, y_pcb, lente_z):
    """ESP32-CAM vertical: PCB 27×40,5 en y_pcb, lente hacia -y, pines y dupont hacia +y."""
    t = box(-13.5, 13.5, y_pcb, y_pcb + 1.6, z0, z0 + 40.5, PCB_ESP)
    t += box(-7, 7, y_pcb - 2.5, y_pcb, z0 + 30, z0 + 40, METAL)              # zócalo microSD
    t += box(-4.5, 4.5, y_pcb - 3.5, y_pcb, lente_z - 4.5, lente_z + 4.5, NEGRO)  # módulo cámara
    t += cyl_y(0, lente_z, 3.6, y_pcb - 7, y_pcb - 3.5, (25, 25, 25))           # lente
    t += cyl_y(0, lente_z, 1.4, y_pcb - 7.05, y_pcb - 6.9, (120, 20, 30))        # cristal rojizo
    t += box(9, 12, y_pcb - 0.8, y_pcb, z0 + 8, z0 + 11, (250, 240, 200))         # LED flash
    yb = y_pcb + 1.6
    t += box(-9, 9, yb, yb + 3, z0 + 12, z0 + 30, METAL)                          # blindaje ESP-32S
    zs = [z0 + 12 + 2.54 * i for i in range(8)]
    for x in (-11.43, 11.43):
        for i, z in enumerate(zs):
            t += box(x - 1.27, x + 1.27, yb, yb + 2.5, z - 1.27, z + 1.27, NEGRO)
            t += box(x - 1.2, x + 1.2, yb + 2.5, yb + 16, z - 1.2, z + 1.2, (35, 35, 35))  # carcasa dupont
            c = DUPONT[(i + (0 if x < 0 else 3)) % 8]
            t += box(x - 0.6, x + 0.6, yb + 16, yb + 24, z - 0.6, z + 0.6, c)
    return t


def hcsr04(z0, y_pcb, invertido):
    """HC-SR04 45×20: transductores hacia -y; pines en el borde superior (o inferior si invertido)."""
    t = box(-22.5, 22.5, y_pcb, y_pcb + 1.6, z0, z0 + 20, PCB_US)
    zc = z0 + 10
    for x in (-13, 13):
        t += cyl_y(x, zc, 8, y_pcb - 12, y_pcb, METAL)
        t += cyl_y(x, zc, 6.5, y_pcb - 12.05, y_pcb - 11.9, (90, 90, 95))
    zx = z0 + 17 if invertido else z0 + 3
    t += box(-5.5, 5.5, y_pcb - 3.5, y_pcb, zx - 2, zx + 2, METAL)                # cristal
    zp = z0 if invertido else z0 + 20
    yh = y_pcb + 1.6
    xs = [-3.81, -1.27, 1.27, 3.81]
    for i, x in enumerate(xs):
        c = [(200, 40, 40), (40, 90, 220), (40, 160, 60), (60, 60, 60)][i]
        if invertido:   # pines hacia abajo (dibujo A: pines arriba porque la placa está girada)
            pass
        t += box(x - 1.2, x + 1.2, yh, yh + 2.5, zp + (0 if not invertido else -14), zp + (14 if not invertido else 0), (35, 35, 35))
    return t


def hcsr04_pines_arriba(z0, y_pcb):
    t = box(-22.5, 22.5, y_pcb, y_pcb + 1.6, z0, z0 + 20, PCB_US)
    zc = z0 + 10
    for x in (-13, 13):
        t += cyl_y(x, zc, 8, y_pcb - 12, y_pcb, METAL)
        t += cyl_y(x, zc, 6.5, y_pcb - 12.05, y_pcb - 11.9, (90, 90, 95))
    return t


def dupont_sensor(y, z_borde):
    t = []
    for i, x in enumerate([-3.81, -1.27, 1.27, 3.81]):
        c = [(200, 40, 40), (40, 90, 220), (40, 160, 60), (60, 60, 60)][i]
        t += box(x - 1.2, x + 1.2, y, y + 2.5, z_borde, z_borde + 14, (35, 35, 35))
        t += box(x - 0.6, x + 0.6, y + 0.6, y + 1.8, z_borde + 14, z_borde + 30, c)
    return t


def diseno_A():
    """Primer plan: ESP32 abajo (lente asoma por la placa), HC-SR04 arriba invertido, los dos entran por arriba."""
    H = 64.3
    t = box(-24.8, 24.8, 0, 2, 0, H, PLA, agujeros([(-13, 54.15, 8.5), (13, 54.15, 8.5), (0, 31, 4.5)]))
    t += box(-35, 35, 0, 25, 0, 3, PLA, ranuras_xy([(-30, 3.4, 10, 22), (30, 3.4, 10, 22)]))
    for s in (-1, 1):
        t += box(s * 13.8, s * 15.8, 2, 9, 3, 44, PLA)            # paredes de la ESP32
        t += box(s * 22.8, s * 24.8, 2, 5, 3, H, PLA)             # paredes del sensor
        t += cuna(s * 25 - 1, s * 25 + 1, 2, 22, 3, 20, PLA)
    t += esp32(3, 6, 31)
    t += hcsr04_pines_arriba(44, 2)
    t += dupont_sensor(3.6, H)
    return t


def diseno_B():
    """Disposición de José: ESP32 arriba (entra por arriba), HC-SR04 abajo al derecho (entra por atrás, tornillos M2)."""
    zE = 23.5; H = zE + 40.8; lz = zE + 28
    t = box(-25, 25, 0, 2, 0, H, PLA, agujeros([(-13, 13, 8.5), (13, 13, 8.5), (0, lz, 5.5)]))
    t += box(-35, 35, 0, 30, 0, 3, PLA, ranuras_xy([(-30, 3.4, 12, 26), (30, 3.4, 12, 26)]))
    for s in (-1, 1):
        t += box(s * 12.5, s * 15.8, 2, 12.2, zE - 2, H, PLA)    # ranuras de la ESP32 (bloque)
        t += cuna(s * 24 - 1, s * 24 + 1, 2, 24, 3, 22, PLA)      # refuerzos / guías del sensor
        for zp in (5, 21):
            t += cyl_y(s * 20.5, zp, 2, 2, 14.5, PLA, 16)        # postes M2 del sensor
    t += esp32(zE, 9.5, lz)
    t += hcsr04_pines_arriba(3, 14.5)
    t += box(-5.5, 5.5, 11, 14.5, 4, 8, METAL)                    # cristal abajo al centro
    t += dupont_sensor(16.1, 23)
    return t


def render(tris, yaw, pitch, W=560, Hh=560, esc=5.2, cz=40):
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)
    def tr(p):
        x, y, z = p[0], p[1], p[2] - cz
        x1, y1 = cy * x - sy * y, sy * x + cy * y          # giro en z
        y2, z2 = cp * y1 - sp * z, sp * y1 + cp * z         # inclinación
        return (W / 2 + x1 * esc, Hh / 2 - z2 * esc, y2)    # y2 = profundidad (mayor = más lejos)
    luz = (-0.4, -0.7, 0.6); n_l = math.sqrt(sum(c * c for c in luz)); luz = [c / n_l for c in luz]
    zb = [1e9] * (W * Hh); px = [FONDO] * (W * Hh)
    for A, B, C, col, mask in tris:
        u = [B[i] - A[i] for i in range(3)]; v = [C[i] - A[i] for i in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        ln = math.sqrt(sum(c * c for c in n)) or 1
        k = 0.45 + 0.55 * abs(sum(n[i] * luz[i] for i in range(3)) / ln)
        cc = tuple(min(255, int(c * k)) for c in col)
        a, b, c = tr(A), tr(B), tr(C)
        den = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(den) < 1e-9: continue
        x0, x1 = max(0, int(min(a[0], b[0], c[0]))), min(W - 1, int(max(a[0], b[0], c[0])) + 1)
        y0, y1 = max(0, int(min(a[1], b[1], c[1]))), min(Hh - 1, int(max(a[1], b[1], c[1])) + 1)
        for yy in range(y0, y1 + 1):
            for xx in range(x0, x1 + 1):
                l1 = ((b[1] - c[1]) * (xx - c[0]) + (c[0] - b[0]) * (yy - c[1])) / den
                l2 = ((c[1] - a[1]) * (xx - c[0]) + (a[0] - c[0]) * (yy - c[1])) / den
                l3 = 1 - l1 - l2
                if l1 < -1e-6 or l2 < -1e-6 or l3 < -1e-6: continue
                d = l1 * a[2] + l2 * b[2] + l3 * c[2]
                k2 = yy * W + xx
                if d >= zb[k2]: continue
                if mask and mask(tuple(l1 * A[i] + l2 * B[i] + l3 * C[i] for i in range(3))): continue
                zb[k2] = d; px[k2] = cc
    img = Image.new('RGB', (W, Hh)); img.putdata(px)
    return img


def hoja(tris, titulo, sub, salida):
    f = ImageFont.truetype('/usr/share/fonts/noto/NotoSans-Regular.ttf', 22)
    fs = ImageFont.truetype('/usr/share/fonts/noto/NotoSans-Regular.ttf', 15)
    v1 = render(tris, math.radians(-35), math.radians(20))       # frente, desde la izquierda
    v2 = render(tris, math.radians(180 + 35), math.radians(20))  # atrás, desde la derecha
    out = Image.new('RGB', (1140, 650), FONDO); out.paste(v1, (10, 70)); out.paste(v2, (570, 70))
    d = ImageDraw.Draw(out)
    d.text((20, 12), titulo, fill=(20, 20, 20), font=f); d.text((20, 42), sub, fill=(70, 70, 70), font=fs)
    d.text((240, 625), 'Frente', fill=(70, 70, 70), font=fs); d.text((790, 625), 'Atrás (abierto)', fill=(70, 70, 70), font=fs)
    out.save(salida)


if __name__ == '__main__':
  hoja(diseno_A(), 'Diseño A (primer plan de Claude)', 'ESP32 abajo, HC-SR04 arriba invertido; los dos entran por arriba', sys.argv[1] + '/diseno_A.png')
  hoja(diseno_B(), 'Diseño B (disposición de José)', 'ESP32 arriba (entra por arriba), HC-SR04 abajo al derecho (entra por atrás, tornillos M2)', sys.argv[1] + '/diseno_B.png')
