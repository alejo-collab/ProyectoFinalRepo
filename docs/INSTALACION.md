# Guía de instalación · PlantaRegado2

## 1. Materiales

| Cantidad | Elemento |
|---|---|
| 1 | STM32F411CEU6 BlackPill + cable USB-C **de datos** |
| 1 | Programador ST-Link V2 (SWD) |
| 1 | Módulo sensor de humedad de suelo resistivo (salida AO) |
| 1 | Bomba de agua DC + su fuente de alimentación |
| 1 | MOSFET de canal N, diodo (por ejemplo 1N4007), resistencias de 220 Ω y 10 kΩ |
| 2 | LEDs + 2 resistencias de 330 Ω |
| — | Protoboard y cables |

## 2. Conexiones

| BlackPill | Va a |
|---|---|
| 3V3 | VCC del sensor |
| GND | GND del sensor, GND de la fuente de la bomba, cátodos de los LEDs, source del MOSFET |
| PA1 | AO del sensor (DO sin conectar) |
| PA2 | 220 Ω → gate del MOSFET (10 kΩ de gate a GND) |
| PA5 | 330 Ω → LED "hidratada" → GND |
| PA6 | 330 Ω → LED "seca" → GND |

La bomba va entre **+V de su fuente** y el **drain** del MOSFET, con el diodo en antiparalelo: el cátodo hacia +V. Todas las tierras deben ser comunes. El esquema completo está en el informe técnico (Fig. 3).

> El sensor da **más voltaje cuanto más seco** está: unos 2.60 V al aire y 1.40 V en agua.

## 3. Firmware (STM32CubeIDE)

1. Instala **STM32CubeIDE**.
2. *File → Import → General → Existing Projects into Workspace* → selecciona la carpeta `PlantaRegado2/` de este repositorio → *Finish*.
3. Clic derecho en el proyecto → **Build Project** (o el martillo 🔨). Debe terminar con `0 errors`.
4. Conecta el ST-Link a la BlackPill: **SWDIO, SWCLK, GND y 3.3 V**.
5. **Run → Run As → STM32 C/C++ Application**. La placa queda programada y arranca sola.

Datos del proyecto, por si se regenera con CubeMX:
- Reloj: HSE 25 MHz → PLL (M=25, N=192, P=2, Q=4) → **SYSCLK 96 MHz**, **USB 48 MHz**.
- ADC1 IN1 (PA1), TIM9 CH1 PWM (PA2), USB_OTG_FS en modo Device con la clase **CDC**, PA5/PA6 como GPIO_Output.
- El código de usuario está en `Core/Src/main.cpp` (archivo C++). Si CubeMX vuelve a crear `main.c`, **bórralo**.

## 4. Interfaz gráfica (Python)

1. Instala **Python 3.10 o superior** desde python.org y marca **"Add Python to PATH"**. tkinter viene incluido.
2. En una terminal, dentro de la carpeta raíz del repositorio (donde está el `.py`):
   ```bash
   pip install -r requirements.txt
   py VisualGUI_RegadoMonitoreoAutomatico.py
   ```
   Si `pip` no funciona, usa `py -m pip install -r requirements.txt`. En Linux o macOS, usa `python3` en lugar de `py`.
3. En la ventana, elige el puerto COM (la BlackPill se selecciona sola) → **Conectar**.

Sin la placa conectada, elige **"DEMO (sin placa)"** para probar la interfaz con una planta simulada.

### Uso
- **Pantalla principal:** el tamagotchi muestra la planta feliz (hidratada) o triste (seca). Mientras la bomba riega aparece la regadera. Los botones *Cactus / Suculenta / Albahaca / Helecho* cambian la meta de humedad.
- **Panel de pruebas** (botón amarillo *PRUEBAS* o *Panel de pruebas*):
  - Botones para la bomba (2 s), los LEDs A6/A5, el PWM, la calibración, las consultas y el muestreo.
  - El botón rojo **VOLVER A AUTO** regresa al control por sensor.
- **Terminal inferior:** muestra los mensajes de la placa y permite escribir cualquier comando a mano.

## 5. Prueba sin interfaz (terminal serie)

Con PuTTY, Tera Term u otra terminal serie: abre el puerto COM a cualquier velocidad (por ejemplo 115200), activa el eco local y escribe:
```
ping            → OK PONG
estado          → OK MODO=AUTO PLANTA=SUCULENTA ...
prueba          → entra al modo de prueba
b               → bomba 2 s
led ambos       → ambos LEDs encendidos
auto            → vuelve al modo automático
```

## 6. Solución de problemas

| Problema | Solución |
|---|---|
| No aparece el puerto COM | Usa un cable USB-C **de datos** y revisa el Administrador de dispositivos |
| "No se pudo abrir COMx" | Cierra PuTTY, el Serial Monitor u otro programa que tenga el puerto abierto |
| `No module named 'serial'` | `pip install -r requirements.txt` |
| `No module named 'tkinter'` | Reinstala Python marcando **tcl/tk and IDLE** |
| La humedad marca 0 % o 100 % siempre | Calibración incorrecta: botón **Restaurar** (`CAL RESET`) o reinicia la placa |
| Al ejecutar el `.py` se abre y se cierra | Ejecútalo con `py archivo.py` desde la terminal, no solo con el nombre del archivo |
