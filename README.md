# PlantaRegado2 · Riego automático con STM32F411 BlackPill

Sistema embebido que **mide la humedad del suelo y riega una planta automáticamente** según el tipo de planta elegido. Se controla y se monitorea por **USB-C** desde una terminal serie o desde **Plantagotchi**, una interfaz gráfica en Python con estilo de tamagotchi.

Proyecto final de **Sistemas Embebidos**, Universidad Tecnológica de Pereira.
Autor: **Alejandro Arbeláez Molina** · alejandro.arbelaez@utp.edu.co

<p align="center">
  <img src="docs/imagenes/FotoInformeGUIPrincipal.png" width="48%">
  <img src="docs/imagenes/FotoInformeGUIPrincipalHumedadInsuficiente.png" width="48%">
</p>

---

## ¿En qué consiste?

1. Un **sensor resistivo de humedad** (ADC1, PA1) mide el suelo y el firmware lo convierte a porcentaje.
2. El porcentaje se compara con la **meta del tipo de planta**:

   | Planta | Meta de humedad |
   |---|---|
   | Cactus | 15 % |
   | Suculenta (por defecto) | 25 % |
   | Albahaca | 45 % |
   | Helecho | 70 % |

3. Si la planta está **seca**, se enciende el LED **A6** y la **bomba de agua** riega mediante **PWM** (TIM9, PA2). Cuando vuelve a estar **hidratada**, se enciende el LED **A5** y la bomba se apaga. Una histéresis del 5 % evita que la bomba se encienda y apague continuamente.
4. Por **USB-C (USB CDC)** se elige la planta, se calibra el sensor, se ajusta el PWM y se entra a un **modo de prueba** para accionar a mano la bomba (2 s) y los LEDs.

## Contenido del repositorio

| Carpeta / archivo | Contenido |
|---|---|
| [`PlantaRegado2/`](PlantaRegado2/) | Firmware: proyecto completo de STM32CubeIDE (C++, HAL) |
| [`VisualGUI_RegadoMonitoreoAutomatico.py`](VisualGUI_RegadoMonitoreoAutomatico.py) | Interfaz Plantagotchi en Python |
| [`requirements.txt`](requirements.txt) | Dependencias de la interfaz (`pyserial`) |
| [`docs/INSTALACION.md`](docs/INSTALACION.md) | **Guía de instalación**: conexiones, programación de la placa y ejecución de la interfaz |
| [`docs/Informe_Tecnico_PlantaRegado2.pdf`](docs/Informe_Tecnico_PlantaRegado2.pdf) | Informe técnico en formato IEEE |
| [`docs/imagenes/`](docs/imagenes/) | Capturas de la interfaz |

## Entregables

| # | Entregable | Dónde |
|---|---|---|
| 1 | Firmware completo y comentado | [`PlantaRegado2/`](PlantaRegado2/) (lógica en [`Core/Src/main.cpp`](PlantaRegado2/Core/Src/main.cpp)) |
| 2 | GUI con instrucciones de instalación y ejecución | [`VisualGUI_RegadoMonitoreoAutomatico.py`](VisualGUI_RegadoMonitoreoAutomatico.py) · [`requirements.txt`](requirements.txt) · [`docs/INSTALACION.md`](docs/INSTALACION.md) |
| 3 | Informe técnico | [`docs/Informe_Tecnico_PlantaRegado2.pdf`](docs/Informe_Tecnico_PlantaRegado2.pdf) |
| 4 | Video de demostración (2–3 min) | [Ver video](https://youtube.com/shorts/Dz3rWgJY0aA) |

## Inicio rápido

```bash
# 1. Programar la placa: importar PlantaRegado2/ en STM32CubeIDE → Build → Run (ST-Link)
# 2. Ejecutar la interfaz (desde la carpeta raíz del repositorio)
pip install -r requirements.txt
py VisualGUI_RegadoMonitoreoAutomatico.py
```

Los pasos detallados están en la **[guía de instalación](docs/INSTALACION.md)**.

## Hardware y pines

| Pin | Función | Conexión |
|---|---|---|
| PA1 | ADC1_IN1 | Salida AO del sensor de humedad (VCC 3.3 V) |
| PA2 | TIM9_CH1 (PWM) | Driver de la bomba (MOSFET N + diodo) |
| PA5 | GPIO | LED planta **hidratada** (330 Ω a GND) |
| PA6 | GPIO | LED planta **seca** (330 Ω a GND) |
| PA11 / PA12 | USB OTG FS | USB-C al computador |
| PA13 / PA14 | SWD | Programación con ST-Link |
| PH0 / PH1 | HSE 25 MHz | SYSCLK 96 MHz, USB 48 MHz |

## Protocolo USB (resumen)

Comandos de texto terminados en Enter; se aceptan mayúsculas o minúsculas. La placa responde `OK ...` o `ERR ...`.

| Comando | Función |
|---|---|
| `PING` | Prueba de comunicación |
| `HUM` / `ESTADO` | Lectura del sensor / estado completo |
| `PLANTAS` / `PLANTA <nombre>` | Lista de plantas / cambiar de planta |
| `PWM FREQ <100-20000> DUTY <0-100>` | Frecuencia y potencia de riego |
| `CAL` / `CAL SECO` / `CAL MOJADO` / `CAL RESET` | Calibración del sensor |
| `STREAM <ms>` | Envío periódico `DATA raw mV % duty` (0 = apagado) |
| `PRUEBA` / `AUTO` | Entrar al modo de prueba / volver al automático |
| `B` | Bomba encendida 2 s (solo en modo prueba) |
| `LED SECA` / `HIDRATADA` / `AMBOS` / `OFF` | Prueba de LEDs (solo en modo prueba) |

Además, la placa avisa por su cuenta: `EVT SECA`, `EVT HIDRATADA`, `EVT FIN_PRUEBA`.
