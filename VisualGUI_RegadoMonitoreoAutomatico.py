"""
VisualGUI_RegadoMonitoreoAutomatico.py  -  PLANTAGOTCHI
Interfaz tipo tamagotchi para el sistema de riego con STM32F411 BlackPill (USB CDC).

    Requisitos : Python 3.10 o superior (tkinter viene incluido) y pyserial
                 pip install pyserial
    Ejecutar   : py VisualGUI_RegadoMonitoreoAutomatico.py

Partes del archivo
    1. Constantes y colores
    2. Estado       -> guarda lo que reporta la placa e interpreta cada línea recibida
    3. Simulador    -> placa virtual (opción "DEMO") para probar sin hardware
    4. Dibujos      -> tamagotchi, plantas, caras, regadera y gráfica (solo usan el Canvas)
    5. Interfaz     -> ventana, botones, conexión serie y bucles de actualización

Protocolo (el mismo que se escribe a mano en la terminal)
    La placa envía:   DATA <raw> <mV> <%> <duty>      EVT SECA | EVT HIDRATADA | EVT FIN_PRUEBA
                      OK ... / ERR ...                 (respuesta a cada comando)
    La interfaz envía: PING, HUM, ESTADO, PLANTAS, PLANTA <nombre>, PRUEBA, AUTO, B,
                       LED SECA|HIDRATADA|AMBOS|OFF, PWM FREQ f DUTY d, CAL [SECO|MOJADO|RESET], STREAM ms
"""

import math
import queue
import random
import threading
import time
from collections import deque

import tkinter as tk
from tkinter import messagebox, ttk

try:
    import serial
    import serial.tools.list_ports
except ImportError:          # sin pyserial solo funciona el modo DEMO
    serial = None


# =============================================================================
# 1. CONSTANTES Y COLORES
# =============================================================================
PLANTAS = {"CACTUS": 15, "SUCULENTA": 25, "ALBAHACA": 45, "HELECHO": 70}   # igual que el firmware
HISTERESIS = 5               # % por debajo del umbral para volver a SECA (igual que el firmware)
STREAM_MS = 200              # cada cuánto envía la placa un DATA para la gráfica
VENTANA_S = 60               # segundos visibles en la gráfica
ESPACIO_TX = 0.08            # s entre comandos (el firmware procesa una línea a la vez)
DEMO = "DEMO (sin placa)"

FONDO = "#f4efe6"
TINTA = "#1f2a24"
CASCARA = "#7fd1c7"
CASCARA_OSC = "#3f9d90"
MARCO_LCD = "#33443a"
LCD = "#dfeccb"
LCD_TINTA = "#24352a"
VERDE = "#2f9e44"
NARANJA = "#e8590c"
AGUA = "#3d9be9"
MACETA = "#d9774b"
MACETA_OSC = "#b65a31"
MEJILLA = "#ff9fb2"
ROJO = "#d62828"

F_UI = ("Segoe UI", 10)
F_UI_B = ("Segoe UI", 10, "bold")
F_LCD = ("Consolas", 12, "bold")
F_LCD_P = ("Consolas", 9, "bold")
F_MONO = ("Consolas", 9)


# =============================================================================
# 2. ESTADO: lo que sabemos de la placa
# =============================================================================
class Estado:
    def __init__(self):
        self.conectado = False
        self.plantas = dict(PLANTAS)
        self.planta = "SUCULENTA"
        self.umbral = PLANTAS["SUCULENTA"]
        self.modo = "AUTO"              # AUTO o PRUEBA
        self.hidratada = None           # None hasta que la placa lo diga
        self.pct = None                 # humedad en %
        self.raw = 0
        self.mv = 0
        self.duty = 0                   # PWM actual de la bomba (%)
        self.freq = 1000
        self.led_seca = False           # LEDs en modo prueba (A6 y A5)
        self.led_hidratada = False
        self.bomba_prueba = False       # True durante los 2 s del comando B
        self.cal_seco = None            # calibración actual del sensor (cuentas del ADC)
        self.cal_mojado = None
        self.historia = deque(maxlen=3000)   # (tiempo, %, duty) para la gráfica

    def feliz(self):
        """La planta está feliz si la placa la reporta HIDRATADA."""
        if self.hidratada is not None:
            return self.hidratada
        return self.pct is not None and self.pct >= self.umbral

    def regando(self):
        """La regadera aparece cuando la bomba está encendida."""
        return self.duty > 0

    def procesar(self, linea, ahora):
        """Interpreta una línea recibida. Devuelve True si vale la pena mostrarla en la terminal."""
        partes = linea.split()
        if not partes:
            return False

        if partes[0] == "DATA" and len(partes) == 5:
            try:
                self.raw, self.mv, self.pct, self.duty = (int(p) for p in partes[1:])
            except ValueError:
                return True
            self.historia.append((ahora, self.pct, self.duty))
            return False                                    # no llenar la terminal

        if linea == "EVT HIDRATADA":
            self.hidratada = True
        elif linea == "EVT SECA":
            self.hidratada = False
        elif linea == "EVT FIN_PRUEBA":
            self.bomba_prueba = False
        elif linea.startswith("OK MODO="):                  # respuesta de ESTADO
            datos = dict(p.split("=", 1) for p in partes[1:] if "=" in p)
            self.modo = "PRUEBA" if datos.get("MODO") == "PRUEBA" else "AUTO"
            self.planta = datos.get("PLANTA", self.planta)
            self.umbral = int(datos.get("UMBRAL", self.umbral))
            if self.modo == "AUTO" and "ESTADO" in datos:
                self.hidratada = datos["ESTADO"] == "HIDRATADA"
            self.duty = int(datos.get("BOMBA", self.duty))
            self.freq = int(datos.get("FREQ", self.freq))
        elif linea.startswith("OK MODO PRUEBA"):
            self.modo = "PRUEBA"
            self.led_seca = self.led_hidratada = self.bomba_prueba = False
        elif linea.startswith("OK MODO AUTOMATICO"):
            self.modo = "AUTO"
            self.bomba_prueba = False
        elif linea.startswith("OK BOMBA"):
            self.bomba_prueba = True
        elif linea.startswith("OK LED"):
            tipo = partes[2] if len(partes) > 2 else ""
            self.led_seca = tipo in ("SECA", "AMBOS")
            self.led_hidratada = tipo in ("HIDRATADA", "AMBOS")
        elif linea.startswith("OK SECO="):                  # respuesta de CAL
            datos = dict(p.split("=", 1) for p in partes[1:] if "=" in p)
            self.cal_seco = int(datos.get("SECO", 0))
            self.cal_mojado = int(datos.get("MOJADO", 0))
        elif partes[0] == "OK" and len(partes) > 1 and all("=" in p for p in partes[1:]) \
                and partes[1].split("=")[0] in PLANTAS:   # respuesta de PLANTAS
            for p in partes[1:]:
                nombre, valor = p.split("=", 1)
                if valor.isdigit():
                    self.plantas[nombre] = int(valor)
        elif partes[0] == "OK" and len(partes) == 3 and partes[1] in self.plantas \
                and partes[2].isdigit():                    # respuesta de PLANTA <nombre>
            self.planta, self.umbral = partes[1], int(partes[2])
        return True


# =============================================================================
# 3. SIMULADOR: placa virtual con el mismo protocolo que el firmware
# =============================================================================
class Simulador:
    def __init__(self, salida):
        self.salida = salida            # función que recibe cada línea "enviada por la placa"
        self.plantas = dict(PLANTAS)
        self.planta = "SUCULENTA"
        self.humedad = 12.0             # humedad "real" de la tierra
        self.hidratada = False
        self.modo = "AUTO"
        self.duty_riego = 80
        self.freq = 1000
        self.duty = 0
        self.prueba_hasta = 0.0
        self.stream_ms = 0
        self.t_stream = 0.0
        self.seco, self.mojado = 3226, 1737
        self.raw, self.pct = self.seco, 0

    def _leer_sensor(self):
        self.raw = int(round(3226 - self.humedad / 100 * (3226 - 1737) + random.uniform(-6, 6)))
        rango = self.seco - self.mojado
        self.pct = 0 if rango <= 0 else max(0, min(100, (self.seco - self.raw) * 100 // rango))

    def _actualizar_estado(self):
        umbral = self.plantas[self.planta]
        nuevo = self.hidratada
        if self.pct >= umbral:
            nuevo = True
        elif self.pct + HISTERESIS < umbral:
            nuevo = False
        if nuevo != self.hidratada:
            self.hidratada = nuevo
            self.salida("EVT HIDRATADA" if nuevo else "EVT SECA")
        self.duty = 0 if self.hidratada else self.duty_riego

    def paso(self, ahora, dt):
        # la tierra se seca sola y la bomba la moja
        self.humedad += (-0.35 + 4.0 * self.duty / 100.0) * dt
        self.humedad = max(0.0, min(100.0, self.humedad))
        self._leer_sensor()
        if self.modo == "AUTO":
            self._actualizar_estado()
        elif self.prueba_hasta and ahora >= self.prueba_hasta:
            self.prueba_hasta = 0.0
            self.duty = 0
            self.salida("EVT FIN_PRUEBA")
        if self.stream_ms and ahora - self.t_stream >= self.stream_ms / 1000:
            self.t_stream = ahora
            self.salida(f"DATA {self.raw} {self.raw * 3300 // 4095} {self.pct} {self.duty}")

    def comando(self, linea, ahora):
        p = linea.strip().upper().split()
        if not p:
            return
        c, a = p[0], p[1:]
        umbral = self.plantas[self.planta]
        if c == "PING":
            self.salida("OK PONG")
        elif c == "HUM":
            self.salida(f"OK {self.raw} {self.raw * 3300 // 4095} {self.pct}")
        elif c == "ESTADO":
            est = "HIDRATADA" if self.pct >= umbral else "SECA"
            modo = "PRUEBA" if self.modo == "PRUEBA" else "AUTO"
            self.salida(f"OK MODO={modo} PLANTA={self.planta} UMBRAL={umbral} HUM={self.pct} "
                        f"RAW={self.raw} ESTADO={est} BOMBA={self.duty} FREQ={self.freq}")
        elif c == "PLANTAS":
            self.salida("OK " + " ".join(f"{n}={u}" for n, u in self.plantas.items()))
        elif c == "PLANTA":
            if not a:
                self.salida(f"OK {self.planta} {umbral}")
            elif a[0] in self.plantas:
                self.planta = a[0]
                self.salida(f"OK {a[0]} {self.plantas[a[0]]}")
            else:
                self.salida("ERR PLANTA (usa PLANTAS para ver la lista)")
        elif c == "PRUEBA":
            self.modo, self.prueba_hasta, self.duty = "PRUEBA", 0.0, 0
            self.salida("OK MODO PRUEBA. Comandos: B | LED SECA | LED HIDRATADA | LED AMBOS | LED OFF | AUTO")
        elif c == "AUTO":
            self.modo, self.prueba_hasta = "AUTO", 0.0
            self._actualizar_estado()
            self.salida("OK MODO AUTOMATICO")
        elif c in ("B", "LED"):
            if self.modo != "PRUEBA":
                self.salida("ERR ENTRA PRIMERO CON PRUEBA")
            elif c == "B":
                self.prueba_hasta = ahora + 2.0
                self.duty = self.duty_riego
                self.salida("OK BOMBA 2 s")
            elif a and a[0] in ("SECA", "HIDRATADA", "AMBOS", "OFF"):
                extra = {"SECA": " (A6)", "HIDRATADA": " (A5)"}.get(a[0], "")
                self.salida(f"OK LED {a[0]}{extra}")
            else:
                self.salida("ERR LED (SECA, HIDRATADA, AMBOS u OFF)")
        elif c == "PWM" and len(a) >= 2:
            for clave, valor in zip(a[0::2], a[1::2]):
                v = int(valor) if valor.lstrip("-").isdigit() else -1
                if clave == "FREQ":
                    if not 100 <= v <= 20000:
                        self.salida("ERR FREQ (100-20000)")
                        return
                    self.freq = v
                elif clave == "DUTY":
                    if not 0 <= v <= 100:
                        self.salida("ERR DUTY (0-100)")
                        return
                    self.duty_riego = v
                    if self.duty:
                        self.duty = v
                else:
                    self.salida("ERR ARGUMENTO")
                    return
            self.salida("OK")
        elif c == "CAL":
            seco, mojado = self.seco, self.mojado
            if not a:
                pass
            elif a[0] == "SECO":
                seco = self.raw
            elif a[0] == "MOJADO":
                mojado = self.raw
            elif a[0] == "RESET":
                seco, mojado = 3226, 1737
            else:
                self.salida("ERR ARGUMENTO")
                return
            if seco < mojado + 300:
                self.salida("ERR CAL (seco debe ser mayor que mojado; usa CAL RESET)")
                return
            self.seco, self.mojado = seco, mojado
            self.salida(f"OK SECO={self.seco} MOJADO={self.mojado}")
        elif c == "STREAM" and a and a[0].isdigit():
            ms = int(a[0])
            if ms != 0 and not 100 <= ms <= 5000:
                self.salida("ERR ARGUMENTO (0 o 100-5000)")
            else:
                self.stream_ms = ms
                self.salida("OK")
        else:
            self.salida("ERR COMANDO")


# =============================================================================
# 4. DIBUJOS (solo usan métodos create_* del Canvas)
# =============================================================================
CX = 200                     # centro horizontal de la pantalla del tamagotchi
BASE = 318                   # altura donde la planta sale de la maceta


def plano(pts):
    return [v for p in pts for v in p]


def rotar(pts, cx, cy, ang):
    """Gira puntos 'ang' grados en sentido antihorario (visual) alrededor de (cx, cy)."""
    a = math.radians(ang)
    co, si = math.cos(a), math.sin(a)
    return [(cx + x * co + y * si, cy - x * si + y * co) for x, y in pts]


def rect_redondeado(c, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


def hoja(c, x, y, ang, largo, ancho, color, borde, grosor=2, tags="dyn"):
    """Hoja en punta que sale de (x, y) con dirección 'ang' (90 = hacia arriba)."""
    a = math.radians(ang)
    ux, uy = math.cos(a), -math.sin(a)
    px, py = -uy, ux
    pts = [(x, y),
           (x + ux * largo * 0.35 + px * ancho, y + uy * largo * 0.35 + py * ancho),
           (x + ux * largo * 0.80 + px * ancho * 0.55, y + uy * largo * 0.80 + py * ancho * 0.55),
           (x + ux * largo, y + uy * largo),
           (x + ux * largo * 0.80 - px * ancho * 0.55, y + uy * largo * 0.80 - py * ancho * 0.55),
           (x + ux * largo * 0.35 - px * ancho, y + uy * largo * 0.35 - py * ancho)]
    c.create_polygon(plano(pts), smooth=True, fill=color, outline=borde, width=grosor, tags=tags)


def colores_planta(feliz, claro, oscuro):
    if feliz:
        return claro, oscuro
    return "#c2b65a", "#8a7f2e"          # amarillenta cuando tiene sed


def dibujar_suculenta(c, feliz, f):
    claro, oscuro = colores_planta(feliz, "#7cc7a0", "#2f7a57")
    medio = "#58ad84" if feliz else "#a99d45"
    vaiven = math.sin(f * 0.15) * 2
    caida = 1.0 if feliz else 1.3                     # triste: hojas más abiertas (caídas)

    def ang(a):
        return max(-5, min(185, 90 + (a - 90) * caida + vaiven))
    for a in (165, 140, 115, 65, 40, 15):
        hoja(c, CX, BASE, ang(a), 88, 20, claro, oscuro)
    for a in (128, 104, 76, 52):
        hoja(c, CX, BASE - 4, ang(a), 72, 17, medio, oscuro)
    for a in (100, 80):
        hoja(c, CX, BASE - 6, ang(a), 52, 13, claro, oscuro)


def dibujar_helecho(c, feliz, f):
    claro, oscuro = colores_planta(feliz, "#6cc26a", "#2e6b30")
    for a in (158, 128, 100, 80, 52, 22):
        ar = math.radians(a + math.sin(f * 0.12 + a) * 2)
        dx, dy = math.cos(ar), -math.sin(ar)
        largo = 128 - abs(90 - a) * 0.45
        curva = (0.05 + 0.30 * abs(math.cos(ar))) + (0.0 if feliz else 0.75)   # triste: se caen
        puntos = []
        for i in range(13):
            t = i / 12
            puntos.append((CX + dx * largo * t, BASE + dy * largo * t + curva * largo * t * t))
        c.create_line(plano(puntos), fill=oscuro, width=3, smooth=True, tags="dyn")
        for i in range(2, 12):                    # foliolos a ambos lados del tallo
            x0, y0 = puntos[i]
            x1, y1 = puntos[i + 1]
            direccion = math.degrees(math.atan2(-(y1 - y0), x1 - x0))
            tam = 19 * (1 - i / 14)
            hoja(c, x0, y0, direccion + 60, tam, 4.5, claro, oscuro, grosor=1)
            hoja(c, x0, y0, direccion - 60, tam, 4.5, claro, oscuro, grosor=1)


def dibujar_cactus(c, feliz, f):
    claro, oscuro = colores_planta(feliz, "#64b86a", "#2f6e34")
    rect_redondeado(c, 178, 196, 222, BASE + 6, 20, fill=claro, outline=oscuro, width=2, tags="dyn")
    if feliz:          # brazos hacia arriba
        rect_redondeado(c, 150, 250, 184, 266, 8, fill=claro, outline=oscuro, width=2, tags="dyn")
        rect_redondeado(c, 150, 214, 166, 266, 8, fill=claro, outline=oscuro, width=2, tags="dyn")
        rect_redondeado(c, 216, 236, 250, 252, 8, fill=claro, outline=oscuro, width=2, tags="dyn")
        rect_redondeado(c, 234, 204, 250, 252, 8, fill=claro, outline=oscuro, width=2, tags="dyn")
    else:              # brazos caídos
        rect_redondeado(c, 150, 250, 184, 266, 8, fill=claro, outline=oscuro, width=2, tags="dyn")
        rect_redondeado(c, 150, 250, 166, 296, 8, fill=claro, outline=oscuro, width=2, tags="dyn")
        rect_redondeado(c, 216, 236, 250, 252, 8, fill=claro, outline=oscuro, width=2, tags="dyn")
        rect_redondeado(c, 234, 236, 250, 282, 8, fill=claro, outline=oscuro, width=2, tags="dyn")
    for x in (192, 200, 208):
        c.create_line(x, 212, x, BASE, fill=oscuro, width=1, tags="dyn")
    for x, y in ((186, 230), (214, 256), (186, 286), (214, 300), (200, 214)):
        c.create_line(x - 4, y - 3, x + 4, y + 3, fill=TINTA, tags="dyn")
    if feliz:          # florecita en la punta
        for k in range(5):
            a = math.radians(k * 72 + f * 3)
            x, y = CX + math.cos(a) * 8, 192 + math.sin(a) * 8
            c.create_oval(x - 6, y - 6, x + 6, y + 6, fill="#ff7aa2", outline="#c94f75", tags="dyn")
        c.create_oval(CX - 5, 187, CX + 5, 197, fill="#ffd35c", outline="#c99a1c", tags="dyn")


def dibujar_albahaca(c, feliz, f):
    claro, oscuro = colores_planta(feliz, "#4cbf4f", "#26782a")
    vaiven = math.sin(f * 0.15) * 3
    c.create_line(CX, BASE, CX + vaiven * 0.5, 200, fill=oscuro, width=4, tags="dyn")
    abrir = 28 if feliz else -12
    for y, tam in ((300, 48), (268, 43), (236, 37)):
        hoja(c, CX, y, abrir + vaiven, tam, 15, claro, oscuro)
        hoja(c, CX, y, 180 - abrir + vaiven, tam, 15, claro, oscuro)
    hoja(c, CX + vaiven * 0.5, 206, 60 if feliz else 20, 26, 10, claro, oscuro)
    hoja(c, CX + vaiven * 0.5, 206, 120 if feliz else 160, 26, 10, claro, oscuro)
    hoja(c, CX + vaiven * 0.5, 204, 90, 24, 9, claro, oscuro)


DIBUJO_PLANTA = {"SUCULENTA": dibujar_suculenta, "HELECHO": dibujar_helecho,
                 "CACTUS": dibujar_cactus, "ALBAHACA": dibujar_albahaca}


def dibujar_maceta(c, etiqueta=None):
    c.create_polygon(140, 330, 260, 330, 246, 402, 154, 402,
                     fill=MACETA, outline=MACETA_OSC, width=2, tags="dyn")
    rect_redondeado(c, 130, 316, 270, 338, 6, fill="#e8895c", outline=MACETA_OSC, width=2, tags="dyn")
    if etiqueta:
        c.create_text(CX, 390, text=etiqueta, fill="#7a3a1d", font=F_LCD_P, tags="dyn")


def dibujar_cara(c, x, y, tipo, f, escala=1.0):
    """tipo: 'feliz', 'triste' o 'dormido'."""
    s = escala
    parpadeo = (f % 45) in (0, 1)
    ex = 15 * s
    if tipo == "dormido":
        for dx in (-ex, ex):
            c.create_arc(x + dx - 6 * s, y - 6 * s, x + dx + 6 * s, y + 4 * s, start=200, extent=140,
                         style="arc", outline=TINTA, width=2, tags="dyn")
        c.create_oval(x - 3 * s, y + 7 * s, x + 3 * s, y + 13 * s, outline=TINTA, width=2, tags="dyn")
        for k in range(3):
            fase = ((f * 0.04) + k / 3) % 1
            c.create_text(x + 30 * s + fase * 30, y - 20 * s - fase * 45, text="z",
                          fill=LCD_TINTA, font=("Consolas", int(9 + fase * 8), "bold"), tags="dyn")
        return
    for dx in (-ex, ex):                                   # ojos
        if parpadeo:
            c.create_line(x + dx - 5 * s, y - 2 * s, x + dx + 5 * s, y - 2 * s,
                          fill=TINTA, width=3, tags="dyn")
        else:
            c.create_oval(x + dx - 5 * s, y - 7 * s, x + dx + 5 * s, y + 3 * s, fill=TINTA, outline="", tags="dyn")
            c.create_oval(x + dx - 2 * s, y - 5 * s, x + dx + 1 * s, y - 2 * s, fill="white", outline="", tags="dyn")
    if tipo == "feliz":
        for dx in (-ex - 9 * s, ex + 9 * s):              # mejillas
            c.create_oval(x + dx - 6 * s, y + 3 * s, x + dx + 6 * s, y + 9 * s, fill=MEJILLA, outline="", tags="dyn")
        c.create_arc(x - 9 * s, y - 4 * s, x + 9 * s, y + 12 * s, start=200, extent=140,
                     style="arc", outline=TINTA, width=3, tags="dyn")
    else:
        for dx, inc in ((-ex, 1), (ex, -1)):              # cejas tristes
            c.create_line(x + dx - 6 * s, y - 12 * s + inc * 3 * s, x + dx + 6 * s, y - 12 * s - inc * 3 * s,
                          fill=TINTA, width=2, tags="dyn")
        c.create_arc(x - 9 * s, y + 6 * s, x + 9 * s, y + 20 * s, start=20, extent=140,
                     style="arc", outline=TINTA, width=3, tags="dyn")
        gota = (f * 0.6) % 14                              # lágrima que baja
        gx, gy = x + ex + 2 * s, y + 4 * s + gota
        c.create_oval(gx - 3, gy - 3, gx + 3, gy + 4, fill=AGUA, outline="", tags="dyn")


def dibujar_regadera(c, x, y, f):
    """Regadera inclinada sobre la planta con gotas cayendo."""
    ang = 38 + math.sin(f * 0.25) * 4
    cuerpo = [(-24, -16), (22, -16), (24, -14), (24, 16), (22, 18), (-22, 18), (-24, 16), (-24, -14)]
    pico = [(-20, 10), (-54, -16), (-49, -21), (-20, 1)]
    asa = [(10 + 16 * math.cos(math.radians(t)), -16 - 16 * math.sin(math.radians(t))) for t in range(0, 181, 20)]
    asa = [(px + 2, py) for px, py in asa]
    c.create_line(plano(rotar(asa, x, y, ang)), fill="#2e5f9e", width=5, smooth=True, tags="dyn")
    c.create_polygon(plano(rotar(pico, x, y, ang)), fill="#5b8def", outline="#2e5f9e", width=2, tags="dyn")
    c.create_polygon(plano(rotar(cuerpo, x, y, ang)), smooth=True, fill="#6fa0f5", outline="#2e5f9e",
                     width=2, tags="dyn")
    franja = [(-24, -2), (24, -2), (24, 4), (-24, 4)]
    c.create_polygon(plano(rotar(franja, x, y, ang)), fill="#ffd35c", outline="", tags="dyn")
    (tx, ty), = rotar([(-53, -19)], x, y, ang)
    c.create_oval(tx - 7, ty - 7, tx + 7, ty + 7, fill="#5b8def", outline="#2e5f9e", width=2, tags="dyn")
    for i in range(9):                                     # gotas
        fase = (f * 0.07 + i / 9) % 1
        gx = tx - 6 + (i % 3) * 6 - fase * 22
        gy = ty + 8 + fase * 85
        c.create_oval(gx - 3, gy - 4, gx + 3, gy + 4, fill=AGUA, outline="", tags="dyn")


def dibujar_flor_ingeniera(c, f):
    """Flor con casco de ingeniero para el panel de pruebas."""
    c.create_line(CX, BASE, CX, 250, fill="#2e6b30", width=5, tags="dyn")
    hoja(c, CX, 300, 30, 34, 11, "#5cb85c", "#2e6b30")
    hoja(c, CX, 285, 150, 30, 10, "#5cb85c", "#2e6b30")
    hx, hy = CX, 226 + math.sin(f * 0.2) * 2
    for k in range(8):
        a = math.radians(k * 45 + 22)
        px, py = hx + math.cos(a) * 34, hy + math.sin(a) * 34
        c.create_oval(px - 17, py - 17, px + 17, py + 17, fill="#ff8fb1", outline="#c94f75", width=2, tags="dyn")
    c.create_oval(hx - 27, hy - 27, hx + 27, hy + 27, fill="#ffd75e", outline="#c99a1c", width=2, tags="dyn")
    dibujar_cara(c, hx, hy + 6, "feliz", f, escala=0.8)
    c.create_arc(hx - 31, hy - 47, hx + 31, hy + 9, start=0, extent=180, style="chord",
                 fill="#ffc83d", outline="#b38600", width=2, tags="dyn")
    rect_redondeado(c, hx - 40, hy - 22, hx + 40, hy - 12, 4, fill="#ffc83d", outline="#b38600", width=2, tags="dyn")
    c.create_line(hx, hy - 46, hx, hy - 22, fill="#b38600", width=4, tags="dyn")


def dibujar_estatico(c):
    """Carcasa del juguete y botones físicos (se dibuja una sola vez)."""
    c.create_oval(14, 14, 386, 650, fill=CASCARA_OSC, outline="", tags="estatico")
    c.create_oval(8, 6, 380, 640, fill=CASCARA, outline=CASCARA_OSC, width=3, tags="estatico")
    c.create_oval(60, 30, 170, 80, fill="#a6e3db", outline="", tags="estatico")      # brillo
    c.create_text(200, 78, text="PLANTAGOTCHI", fill="#ffffff", font=("Segoe UI", 20, "bold"), tags="estatico")
    rect_redondeado(c, 30, 104, 370, 456, 22, fill=MARCO_LCD, outline="", tags="estatico")
    rect_redondeado(c, 44, 118, 356, 442, 12, fill=LCD, outline="#9fb48d", width=2, tags="estatico")
    botones = (("btn_izq", 110, "◀ PLANTA"), ("btn_centro", 200, "PRUEBAS"), ("btn_der", 290, "PLANTA ▶"))
    for tag, x, texto in botones:
        c.create_oval(x - 27, 497, x + 27, 551, fill=CASCARA_OSC, outline="", tags=("estatico", tag))
        c.create_oval(x - 26, 492, x + 26, 544, fill="#ffde59" if tag == "btn_centro" else "#ff8fab",
                      outline="#ffffff", width=3, tags=("estatico", tag))
        c.create_text(x, 568, text=texto, fill="#1d4f48", font=("Segoe UI", 10, "bold"), tags=("estatico", tag))


def dibujar_pantalla(c, e, f):
    """Contenido de la pantalla: cambia en cada cuadro de animación."""
    c.delete("dyn")
    if not e.conectado:
        dibujar_maceta(c)
        DIBUJO_PLANTA.get(e.planta, dibujar_suculenta)(c, True, 0)
        dibujar_cara(c, CX, 362, "dormido", f)
        c.create_text(CX, 146, text="SIN CONEXIÓN", fill=LCD_TINTA, font=F_LCD, tags="dyn")
        c.create_text(CX, 422, text="elige el puerto y pulsa Conectar", fill=LCD_TINTA, font=F_LCD_P, tags="dyn")
        return

    if e.modo == "PRUEBA":
        dibujar_maceta(c, "TEST")
        dibujar_flor_ingeniera(c, f)
        if e.regando():
            dibujar_regadera(c, 300, 206, f)
        c.create_text(60, 140, text="MODO PRUEBA", anchor="w", fill=LCD_TINTA, font=F_LCD, tags="dyn")
        for x, nombre, encendido, color in ((280, "A6", e.led_seca, "#ff5a5a"),
                                            (322, "A5", e.led_hidratada, "#2fd16a")):
            c.create_oval(x - 10, 130, x + 10, 150, fill=color if encendido else "#c3d1b1",
                          outline=LCD_TINTA, width=2, tags="dyn")
            c.create_text(x, 162, text=nombre, fill=LCD_TINTA, font=F_LCD_P, tags="dyn")
        texto = "bomba ON" if e.regando() else "listo para probar"
        c.create_text(CX, 422, text=texto, fill=LCD_TINTA, font=F_LCD_P, tags="dyn")
        return

    feliz = e.feliz()
    dibujar_maceta(c)
    DIBUJO_PLANTA.get(e.planta, dibujar_suculenta)(c, feliz, f)
    dibujar_cara(c, CX, 362, "feliz" if feliz else "triste", f)
    if e.regando():
        dibujar_regadera(c, 300, 206, f)
    elif feliz and f % 60 < 30:                            # corazoncito que sube
        sube = (f % 60) * 1.4
        c.create_text(258, 236 - sube, text="♥", fill="#ff5c8a", font=("Segoe UI", 16, "bold"), tags="dyn")

    c.create_text(58, 138, text=e.planta, anchor="w", fill=LCD_TINTA, font=F_LCD, tags="dyn")
    pct = "--" if e.pct is None else f"{e.pct}%"
    c.create_text(342, 138, text=pct, anchor="e", fill=LCD_TINTA, font=("Consolas", 16, "bold"), tags="dyn")
    if e.regando():
        mensaje = "regando..."
    elif feliz:
        mensaje = "¡estoy feliz!"
    else:
        mensaje = "tengo sed..."
    c.create_text(58, 160, text=mensaje, anchor="w", fill=LCD_TINTA, font=F_LCD_P, tags="dyn")

    x0, x1, y0, y1 = 92, 340, 416, 428                     # barra de humedad con la meta
    c.create_text(56, 422, text="HUM", anchor="w", fill=LCD_TINTA, font=F_LCD_P, tags="dyn")
    c.create_rectangle(x0, y0, x1, y1, outline=LCD_TINTA, width=2, tags="dyn")
    if e.pct:
        c.create_rectangle(x0 + 2, y0 + 2, x0 + 2 + (x1 - x0 - 4) * e.pct / 100, y1 - 2,
                           fill=VERDE if feliz else NARANJA, outline="", tags="dyn")
    xm = x0 + (x1 - x0) * e.umbral / 100
    c.create_line(xm, y0 - 5, xm, y1 + 5, fill=LCD_TINTA, width=2, tags="dyn")


def dibujar_grafica(c, ancho, alto, historia, ahora, umbral):
    """Humedad (%) de los últimos VENTANA_S segundos, con la meta y los tramos de riego."""
    c.delete("all")
    iz, de, ar, ab = 46, 14, 14, 30
    w, h = ancho - iz - de, alto - ar - ab

    def X(t):
        return iz + w * (1 - (ahora - t) / VENTANA_S)

    def Y(p):
        return ar + h * (1 - p / 100)
    c.create_rectangle(iz, Y(100), iz + w, Y(umbral), fill="#e7f5e3", outline="")    # zona feliz
    c.create_rectangle(iz, Y(umbral), iz + w, Y(0), fill="#fdf0e4", outline="")     # zona de sed
    for p in (0, 25, 50, 75, 100):
        c.create_line(iz, Y(p), iz + w, Y(p), fill="#d9d9d9", dash=(2, 3))
        c.create_text(iz - 6, Y(p), text=f"{p}%", anchor="e", fill="#555555", font=("Segoe UI", 8))
    for s in range(0, VENTANA_S + 1, 15):
        x = iz + w * (1 - s / VENTANA_S)
        c.create_text(x, ar + h + 14, text="ahora" if s == 0 else f"-{s} s", anchor="e" if s == 0 else "center",
                      fill="#555555", font=("Segoe UI", 8))
    c.create_rectangle(iz, ar, iz + w, ar + h, outline="#9a9a9a")

    puntos = [(t, p, d) for t, p, d in historia if ahora - t <= VENTANA_S]
    for (t0, _, d0), (t1, _, _) in zip(puntos, puntos[1:]):             # tramos con la bomba encendida
        if d0 > 0:
            c.create_rectangle(X(t0), ar + h - 9, X(t1) + 1, ar + h - 1, fill=AGUA, outline="")
    c.create_line(iz, Y(umbral), iz + w, Y(umbral), fill=VERDE, width=2, dash=(6, 4))
    c.create_text(iz + 6, Y(umbral) - 9, text=f"meta {umbral}%", anchor="w", fill=VERDE,
                  font=("Segoe UI", 8, "bold"))
    if len(puntos) >= 2:
        c.create_line(plano((X(t), Y(p)) for t, p, _ in puntos), fill="#2b6cb0", width=2)
    if puntos:
        t, p, _ = puntos[-1]
        c.create_oval(X(t) - 4, Y(p) - 4, X(t) + 4, Y(p) + 4, fill="#2b6cb0", outline="white")
    c.create_rectangle(iz + w - 130, ar + 6, iz + w - 118, ar + 14, fill=AGUA, outline="")
    c.create_text(iz + w - 114, ar + 10, text="bomba encendida", anchor="w", fill="#555555", font=("Segoe UI", 8))


# =============================================================================
# 5. INTERFAZ
# =============================================================================
class Boton(tk.Label):
    """Botón plano con colores fijos (los tk.Button no respetan el color en todos los sistemas)."""
    ESTILOS = {
        "blanco": ("#ffffff", "#111111", "#e9e9e9"),
        "negro": ("#111111", "#ffffff", "#3a3a3a"),
        "rojo": (ROJO, "#ffffff", "#a61e1e"),
        "verde": (VERDE, "#ffffff", "#24803a"),
        "suave": ("#ffffff", "#1f3b2d", "#eef6ec"),
    }

    def __init__(self, master, texto, comando, estilo="blanco", ancho=None, fuente=F_UI_B):
        super().__init__(master, text=texto, cursor="hand2", padx=10, pady=5, font=fuente,
                         highlightthickness=2, highlightbackground="#111111", bd=0, width=ancho)
        self.comando = comando
        self._nombre = None
        self.estilo(estilo)
        self.bind("<Button-1>", lambda _e: self.comando())
        self.bind("<Enter>", lambda _e: self.config(bg=self._hover))
        self.bind("<Leave>", lambda _e: self.config(bg=self._fondo))

    def estilo(self, nombre):
        if nombre == self._nombre:          # sin cambios: no borra el efecto hover
            return
        self._nombre = nombre
        self._fondo, texto, self._hover = self.ESTILOS[nombre]
        self.config(bg=self._fondo, fg=texto)


class App:
    def __init__(self, root):
        self.root = root
        root.title("Plantagotchi - Riego STM32")
        root.configure(bg=FONDO)
        root.resizable(False, False)

        self.estado = Estado()
        self.rx = queue.Queue()          # líneas que llegan de la placa (o del simulador)
        self.tx = deque()                # comandos pendientes por enviar
        self.t_ultimo_tx = 0.0
        self.puerto = None
        self.sim = None
        self.t_sim = time.monotonic()
        self.cuadro = 0
        self.panel_visible = None

        self._crear_ventana()
        dibujar_estatico(self.toy)
        self.refrescar_puertos()

        root.after(30, self.bucle_comunicacion)
        root.after(80, self.bucle_animacion)
        root.after(250, self.bucle_grafica)
        root.protocol("WM_DELETE_WINDOW", self.cerrar)

    # ---------------- construcción de la ventana ----------------
    def _crear_ventana(self):
        self.toy = tk.Canvas(self.root, width=392, height=660, bg=FONDO, highlightthickness=0)
        self.toy.grid(row=0, column=0, padx=(12, 4), pady=8)
        self.toy.tag_bind("btn_izq", "<Button-1>", lambda _e: self.cambiar_planta(-1))
        self.toy.tag_bind("btn_der", "<Button-1>", lambda _e: self.cambiar_planta(+1))
        self.toy.tag_bind("btn_centro", "<Button-1>", lambda _e: self.entrar_prueba())
        for tag in ("btn_izq", "btn_der", "btn_centro"):
            self.toy.tag_bind(tag, "<Enter>", lambda _e: self.toy.config(cursor="hand2"))
            self.toy.tag_bind(tag, "<Leave>", lambda _e: self.toy.config(cursor=""))

        der = tk.Frame(self.root, bg=FONDO)
        der.grid(row=0, column=1, sticky="n", padx=(4, 12), pady=8)

        # conexión
        barra = tk.Frame(der, bg=FONDO)
        barra.pack(fill="x")
        tk.Label(barra, text="Puerto:", bg=FONDO, font=F_UI_B).pack(side="left")
        self.combo = ttk.Combobox(barra, width=36, state="readonly")
        self.combo.pack(side="left", padx=6)
        Boton(barra, "↻", self.refrescar_puertos).pack(side="left")
        self.btn_conectar = Boton(barra, "Conectar", self.conectar_o_desconectar, "negro", ancho=11)
        self.btn_conectar.pack(side="left", padx=6)
        self.lbl_con = tk.Label(barra, text="● Desconectado", fg=ROJO, bg=FONDO, font=F_UI_B)
        self.lbl_con.pack(side="left", padx=4)

        # tarjeta de humedad
        tarjeta = tk.Frame(der, bg="white", highlightthickness=2, highlightbackground="#111111")
        tarjeta.pack(fill="x", pady=(8, 6))
        self.lbl_hum = tk.Label(tarjeta, text="-- %", font=("Segoe UI", 34, "bold"), bg="white", fg=TINTA, width=6)
        self.lbl_hum.pack(side="left", padx=(10, 4))
        info = tk.Frame(tarjeta, bg="white")
        info.pack(side="left", fill="x", pady=6)
        self.lbl_estado = tk.Label(info, text="Humedad de la tierra", font=("Segoe UI", 13, "bold"), bg="white",
                                   fg=TINTA, anchor="w")
        self.lbl_estado.pack(fill="x")
        self.lbl_info = tk.Label(info, text="", font=F_UI, bg="white", fg="#444444", anchor="w", justify="left")
        self.lbl_info.pack(fill="x")

        # gráfica
        self.graf = tk.Canvas(der, width=660, height=176, bg="white", highlightthickness=2,
                              highlightbackground="#111111")
        self.graf.pack()

        # panel cambiante: AUTO o PRUEBA
        self.contenedor = tk.Frame(der, bg=FONDO, height=252)
        self.contenedor.pack(fill="x", pady=6)
        self.contenedor.pack_propagate(False)
        self.panel_auto = self._crear_panel_auto(self.contenedor)
        self.panel_prueba = self._crear_panel_prueba(self.contenedor)

        # terminal
        term = tk.Frame(der, bg=FONDO)
        term.pack(fill="x")
        self.log = tk.Text(term, height=4, width=82, font=F_MONO, bg="#101820", fg="#d7e3d7",
                           insertbackground="white", relief="flat", state="disabled")
        self.log.pack(fill="x")
        for tag, color in (("tx", "#7cc4ff"), ("err", "#ff8080"), ("evt", "#8cf5a0"), ("info", "#f5d76e")):
            self.log.tag_config(tag, foreground=color)
        fila = tk.Frame(term, bg=FONDO)
        fila.pack(fill="x", pady=(4, 0))
        tk.Label(fila, text="Comando:", bg=FONDO, font=F_UI_B).pack(side="left")
        self.entrada = tk.Entry(fila, font=F_MONO, width=60, relief="solid", bd=1)
        self.entrada.pack(side="left", padx=6, ipady=3)
        self.entrada.bind("<Return>", lambda _e: self.enviar_manual())
        Boton(fila, "Enviar", self.enviar_manual, "negro").pack(side="left")

    def _crear_panel_auto(self, padre):
        p = tk.Frame(padre, bg=FONDO)
        tk.Label(p, text="Tipo de planta (cambia la humedad que necesita para estar feliz)",
                 bg=FONDO, font=F_UI_B).pack(anchor="w", pady=(4, 6))
        fila = tk.Frame(p, bg=FONDO)
        fila.pack(anchor="w")
        self.botones_planta = {}
        for nombre in PLANTAS:
            b = Boton(fila, "", lambda n=nombre: self.elegir_planta(n), "suave", ancho=14)
            b.pack(side="left", padx=(0, 8))
            self.botones_planta[nombre] = b
        tk.Label(p, text="En modo automático la bomba riega sola cuando la planta está seca\n"
                         "y se apaga cuando vuelve a estar hidratada.",
                 bg=FONDO, fg="#444444", font=F_UI, justify="left").pack(anchor="w", pady=10)
        Boton(p, "Panel de pruebas", self.entrar_prueba, "negro").pack(anchor="w")
        return p

    def _crear_panel_prueba(self, padre):
        p = tk.Frame(padre, bg=FONDO)

        def fila(texto):
            f = tk.Frame(p, bg=FONDO)
            f.pack(fill="x", pady=3)
            tk.Label(f, text=texto, bg=FONDO, font=F_UI_B, width=12, anchor="w").pack(side="left")
            return f

        f = fila("Actuadores")
        self.btn_bomba = Boton(f, "Bomba 2 s", lambda: self.enviar("B"), "negro", ancho=14)
        self.btn_bomba.pack(side="left", padx=(0, 6))
        self.btn_led6 = Boton(f, "LED A6 · Seca", lambda: self.alternar_led("seca"), "blanco", ancho=16)
        self.btn_led6.pack(side="left", padx=(0, 6))
        self.btn_led5 = Boton(f, "LED A5 · Hidratada", lambda: self.alternar_led("hidratada"), "blanco", ancho=16)
        self.btn_led5.pack(side="left")

        f = fila("PWM bomba")
        tk.Label(f, text="Frec. (Hz)", bg=FONDO, font=F_UI).pack(side="left")
        self.var_freq = tk.StringVar(value="1000")
        tk.Spinbox(f, from_=100, to=20000, increment=100, textvariable=self.var_freq, width=7,
                   font=F_UI, relief="solid", bd=1).pack(side="left", padx=(4, 10))
        tk.Label(f, text="Duty (%)", bg=FONDO, font=F_UI).pack(side="left")
        self.var_duty = tk.IntVar(value=80)
        tk.Scale(f, from_=0, to=100, orient="horizontal", variable=self.var_duty, length=150, bg=FONDO,
                 highlightthickness=0, troughcolor="#ffffff", font=("Segoe UI", 8)).pack(side="left", padx=4)
        Boton(f, "Aplicar PWM", self.aplicar_pwm, "negro").pack(side="left", padx=6)

        f = fila("Calibración")
        Boton(f, "Sensor SECO", lambda: self.calibrar("SECO"), "blanco").pack(side="left", padx=(0, 6))
        Boton(f, "Sensor MOJADO", lambda: self.calibrar("MOJADO"), "negro").pack(side="left", padx=(0, 6))
        Boton(f, "Restaurar", lambda: self.calibrar("RESET"), "blanco").pack(side="left", padx=(0, 10))
        self.lbl_cal = tk.Label(f, text="", bg=FONDO, fg="#555555", font=("Segoe UI", 9))
        self.lbl_cal.pack(side="left")

        f = fila("Consultas")
        for i, cmd in enumerate(("PING", "HUM", "ESTADO", "PLANTAS")):
            Boton(f, cmd, lambda c=cmd: self.enviar(c), "blanco" if i % 2 == 0 else "negro",
                  ancho=8).pack(side="left", padx=(0, 6))

        f = fila("Muestreo")
        self.botones_stream = {}
        for ms in (100, 200, 500, 1000):
            b = Boton(f, f"{ms} ms", lambda m=ms: self.cambiar_stream(m), "blanco", ancho=7)
            b.pack(side="left", padx=(0, 6))
            self.botones_stream[ms] = b
        self.stream_actual = STREAM_MS

        Boton(p, "VOLVER A AUTO", self.volver_auto, "rojo", fuente=("Segoe UI", 11, "bold")).pack(fill="x", pady=(6, 0))
        return p

    # ---------------- conexión ----------------
    def refrescar_puertos(self):
        opciones, elegido = [], None
        if serial is not None:
            for p in serial.tools.list_ports.comports():
                texto = f"{p.device} - {p.description}"
                opciones.append(texto)
                if p.vid == 0x0483 and elegido is None:   # 0x0483 = STMicroelectronics
                    elegido = texto
        else:
            self.escribir("pyserial no está instalado: ejecuta  pip install pyserial  (por ahora solo DEMO)", "err")
        opciones.append(DEMO)
        self.combo["values"] = opciones
        self.combo.set(elegido or opciones[0])

    def conectar_o_desconectar(self):
        if self.estado.conectado:
            self.desconectar("Desconectado")
            return
        eleccion = self.combo.get()
        self.estado = Estado()
        self.tx.clear()
        if eleccion == DEMO:
            self.sim = Simulador(self.rx.put)
            self.t_sim = time.monotonic()
            nombre = "DEMO"
        else:
            if serial is None:
                self.escribir("Instala pyserial para usar la placa: pip install pyserial", "err")
                return
            dispositivo = eleccion.split(" - ")[0]
            try:
                self.puerto = serial.Serial(dispositivo, 115200, timeout=0.1)
            except Exception as error:
                self.escribir(f"No se pudo abrir {dispositivo}: {error}", "err")
                self.escribir("¿Está abierto en PuTTY u otra terminal? Ciérrala e intenta de nuevo.", "info")
                return
            threading.Thread(target=self._hilo_lector, args=(self.puerto,), daemon=True).start()
            nombre = dispositivo
        self.estado.conectado = True
        self.btn_conectar.config(text="Desconectar")
        self.lbl_con.config(text=f"● Conectado {nombre}", fg=VERDE)
        self.escribir(f"Conectado a {nombre}", "info")
        for cmd in ("PING", "PLANTAS", "ESTADO", "CAL", f"STREAM {STREAM_MS}"):
            self.enviar(cmd)

    def desconectar(self, motivo):
        if self.puerto is not None:
            try:
                self.puerto.write(b"STREAM 0\n")
            except Exception:
                pass
            puerto, self.puerto = self.puerto, None
            try:
                puerto.close()
            except Exception:
                pass
        self.sim = None
        self.estado.conectado = False
        self.btn_conectar.config(text="Conectar")
        self.lbl_con.config(text="● Desconectado", fg=ROJO)
        self.escribir(motivo, "info")

    def _hilo_lector(self, puerto):
        """Hilo aparte: lee del puerto y deja cada línea COMPLETA en la cola self.rx."""
        pendiente = b""
        while True:
            try:
                datos = puerto.read(puerto.in_waiting or 1)   # espera como máximo el timeout (0.1 s)
            except Exception:
                self.rx.put(f"__ERROR_PUERTO__{id(puerto)}")
                return
            if not puerto.is_open:
                return
            pendiente += datos
            while b"\n" in pendiente:                          # la placa termina cada línea con \r\n
                linea, pendiente = pendiente.split(b"\n", 1)
                texto = linea.decode("ascii", errors="ignore").strip()
                if texto:
                    self.rx.put(texto)

    def enviar(self, comando):
        if not self.estado.conectado:
            self.escribir(f"(sin conexión) {comando}", "err")
            return
        self.tx.append(comando)

    def enviar_manual(self):
        texto = self.entrada.get().strip()
        if texto:
            self.enviar(texto)
            self.entrada.delete(0, "end")

    # ---------------- acciones de la interfaz ----------------
    def elegir_planta(self, nombre):
        self.enviar(f"PLANTA {nombre}")

    def cambiar_planta(self, paso):
        if self.estado.modo != "AUTO":
            self.escribir("En modo prueba se muestra la flor ingeniera; vuelve a AUTO para cambiar la planta.", "info")
            return
        nombres = list(PLANTAS)
        i = nombres.index(self.estado.planta) if self.estado.planta in nombres else 0
        self.elegir_planta(nombres[(i + paso) % len(nombres)])

    def entrar_prueba(self):
        if self.estado.modo == "PRUEBA":
            self.escribir("Ya estás en modo prueba. Usa el botón rojo para volver a AUTO.", "info")
            return
        self.enviar("PRUEBA")

    def volver_auto(self):
        self.enviar("AUTO")
        self.enviar("ESTADO")

    def alternar_led(self, cual):
        seca, hid = self.estado.led_seca, self.estado.led_hidratada
        if cual == "seca":
            seca = not seca
        else:
            hid = not hid
        comando = {(True, True): "AMBOS", (True, False): "SECA", (False, True): "HIDRATADA",
                   (False, False): "OFF"}[(seca, hid)]
        self.enviar(f"LED {comando}")

    def aplicar_pwm(self):
        try:
            freq = int(self.var_freq.get())
        except ValueError:
            self.escribir("La frecuencia debe ser un número entre 100 y 20000", "err")
            return
        self.enviar(f"PWM FREQ {freq} DUTY {self.var_duty.get()}")

    def calibrar(self, tipo):
        """Pide confirmación: una calibración con el sensor en el lugar equivocado deja la humedad en 0 % o 100 %."""
        e = self.estado
        if tipo == "RESET":
            pregunta = "¿Volver a la calibración de fábrica?\nSeco = 3226 (2.60 V)   Mojado = 1737 (1.40 V)"
        else:
            donde = "AL AIRE, limpio y seco" if tipo == "SECO" else "SUMERGIDO EN AGUA"
            porcentaje = "0 %" if tipo == "SECO" else "100 %"
            pregunta = (f"¿El sensor está {donde}?\n\nLa lectura actual ({e.raw} cuentas = {e.mv} mV) "
                        f"pasará a ser el {porcentaje} de humedad.\n\nRecuerda: este sensor da MÁS voltaje "
                        f"cuanto más SECO está.")
        if messagebox.askyesno("Calibrar sensor", pregunta, parent=self.root):
            self.enviar(f"CAL {tipo}")

    def cambiar_stream(self, ms):
        self.stream_actual = ms
        self.enviar(f"STREAM {ms}")

    # ---------------- terminal ----------------
    def escribir(self, texto, tag=None):
        self.log.config(state="normal")
        self.log.insert("end", texto + "\n", tag)
        if int(self.log.index("end-1c").split(".")[0]) > 400:
            self.log.delete("1.0", "100.0")
        self.log.see("end")
        self.log.config(state="disabled")

    # ---------------- bucles periódicos ----------------
    def bucle_comunicacion(self):
        ahora = time.monotonic()
        if self.sim is not None:                      # la placa virtual avanza en el tiempo
            self.sim.paso(ahora, ahora - self.t_sim)
            self.t_sim = ahora

        while True:                                   # todo lo que llegó
            try:
                linea = self.rx.get_nowait()
            except queue.Empty:
                break
            if linea.startswith("__ERROR_PUERTO__"):
                if self.puerto is not None and linea == f"__ERROR_PUERTO__{id(self.puerto)}":
                    self.desconectar("Se perdió la conexión con la placa (¿se desconectó el cable?)")
                continue
            if not self.estado.conectado:
                continue
            if self.estado.procesar(linea, ahora):
                tag = "err" if linea.startswith("ERR") else "evt" if linea.startswith("EVT") else None
                self.escribir("< " + linea, tag)

        if self.tx and ahora - self.t_ultimo_tx >= ESPACIO_TX:   # un comando a la vez
            comando = self.tx.popleft()
            self.t_ultimo_tx = ahora
            self.escribir("> " + comando, "tx")
            if self.sim is not None:
                self.sim.comando(comando, ahora)
            elif self.puerto is not None:
                try:
                    self.puerto.write((comando + "\n").encode("ascii", errors="ignore"))
                except Exception:
                    self.desconectar("No se pudo escribir en el puerto")

        self.actualizar_textos()
        self.root.after(30, self.bucle_comunicacion)

    def bucle_animacion(self):
        self.cuadro += 1
        dibujar_pantalla(self.toy, self.estado, self.cuadro)
        self.root.after(80, self.bucle_animacion)

    def bucle_grafica(self):
        dibujar_grafica(self.graf, 664, 180, self.estado.historia, time.monotonic(), self.estado.umbral)
        self.root.after(250, self.bucle_grafica)

    def actualizar_textos(self):
        e = self.estado
        panel = "PRUEBA" if e.modo == "PRUEBA" and e.conectado else "AUTO"
        if panel != self.panel_visible:               # cambia de pestaña según el modo
            (self.panel_auto if panel == "PRUEBA" else self.panel_prueba).pack_forget()
            (self.panel_prueba if panel == "PRUEBA" else self.panel_auto).pack(fill="both", expand=True)
            self.panel_visible = panel

        if e.pct is None or not e.conectado:
            self.lbl_hum.config(text="-- %", fg=TINTA)
        else:
            self.lbl_hum.config(text=f"{e.pct} %", fg=VERDE if e.feliz() else NARANJA)
        if not e.conectado:
            titulo = "Humedad de la tierra"
        elif e.modo == "PRUEBA":
            titulo = "Modo PRUEBA: el sensor no controla nada"
        elif e.regando():
            titulo = "Seca: regando..."
        else:
            titulo = "Hidratada: ¡planta feliz!" if e.feliz() else "Seca: tiene sed"
        self.lbl_estado.config(text=titulo)
        self.lbl_info.config(text=f"Planta: {e.planta} (meta {e.umbral} %)   ·   Bomba: {e.duty} %"
                                  f"   ·   Modo: {e.modo}\nSensor: {e.raw} cuentas = {e.mv} mV"
                                  f"   ·   PWM: {e.freq} Hz"
                                  + (f"   ·   Cal: {e.cal_seco}/{e.cal_mojado}" if e.cal_seco else ""))

        for nombre, b in self.botones_planta.items():
            b.config(text=f"{nombre.capitalize()}  {e.plantas.get(nombre, '')}%")
            b.estilo("verde" if nombre == e.planta else "suave")
        self.btn_led6.estilo("negro" if e.led_seca else "blanco")
        self.btn_led5.estilo("negro" if e.led_hidratada else "blanco")
        self.btn_bomba.config(text="Bomba: regando..." if e.bomba_prueba else "Bomba 2 s")
        if e.cal_seco is not None:
            self.lbl_cal.config(text=f"seco {e.cal_seco} · mojado {e.cal_mojado}")
        for ms, b in self.botones_stream.items():
            b.estilo("negro" if ms == self.stream_actual else "blanco")

    def cerrar(self):
        if self.estado.conectado:
            self.desconectar("Cerrando")
        self.root.destroy()


if __name__ == "__main__":
    ventana = tk.Tk()
    App(ventana)
    ventana.mainloop()