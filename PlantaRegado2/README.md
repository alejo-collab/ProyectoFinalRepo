# Firmware · PlantaRegado2

Proyecto de STM32CubeIDE para la **STM32F411CEU6 BlackPill**, escrito en C++ con la HAL de ST.

## Archivos principales

| Archivo | Contenido |
|---|---|
| `Core/Src/main.cpp` | Lógica del sistema: lectura de humedad, estado por planta con histéresis, control de la bomba, modos AUTO/PRUEBA e intérprete de comandos USB |
| `Core/Src/ADC_Driver.cpp` / `Core/Inc/ADC_Driver.h` | Lectura de un canal del ADC y conversión a milivoltios |
| `Core/Src/PWM_Driver.cpp` / `Core/Inc/PWM_Driver.h` | PWM en TIM9: cálculo de PSC/ARR según la frecuencia y de CCR según el ciclo útil |
| `USB_DEVICE/App/usbd_cdc_if.c` | Recepción USB: arma la línea de comando y avisa a `main.cpp` |
| `PlantaRegado2.ioc` | Configuración de CubeMX (pines, reloj, periféricos) |

Para abrir y programar el proyecto, sigue [`../docs/INSTALACION.md`](../docs/INSTALACION.md#3-firmware-stm32cubeide).
