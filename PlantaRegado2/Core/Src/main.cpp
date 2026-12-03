/* USER CODE BEGIN Header */
/**
  ******************************************************************************
  * @file           : main.cpp
  * @brief          : Riego automático: sensor de humedad (PA1), bomba PWM (PA2),
  *                   LEDs de estado (A5 hidratada, A6 seca) y control por USB-C
  ******************************************************************************
  * @attention
  *
  * Copyright (c) 2026 STMicroelectronics.
  * All rights reserved.
  *
  * This software is licensed under terms that can be found in the LICENSE file
  * in the root directory of this software component.
  * If no LICENSE file comes with this software, it is provided AS-IS.
  *
  ******************************************************************************
  */
/* USER CODE END Header */
/* Includes ------------------------------------------------------------------*/
#include "main.h"
#include "usb_device.h"

/* Private includes ----------------------------------------------------------*/
/* USER CODE BEGIN Includes */
#include "usbd_cdc_if.h"
#include "ADC_Driver.h"
#include "PWM_Driver.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <ctype.h>
/* USER CODE END Includes */

/* Private typedef -----------------------------------------------------------*/
/* USER CODE BEGIN PTD */

/* USER CODE END PTD */

/* Private define ------------------------------------------------------------*/
/* USER CODE BEGIN PD */
#define CANAL_HUMEDAD      ADC_CHANNEL_1   // PA1: salida AO del sensor de humedad

// Pines con etiqueta en CubeMX (definidos en main.h)
#define LED_SECA_PORT      Seco_GPIO_Port       // A6: se enciende cuando la planta está SECA
#define LED_SECA_PIN       Seco_Pin
#define LED_HIDRATADA_PORT Hidratado_GPIO_Port  // A5: se enciende cuando la planta está HIDRATADA
#define LED_HIDRATADA_PIN  Hidratado_Pin

#define HISTERESIS         5               // % por DEBAJO del umbral para volver a SECA
#define TIEMPO_PRUEBA_MS   2000            // duración del comando B (prueba de la bomba)
/* USER CODE END PD */

/* Private macro -------------------------------------------------------------*/
/* USER CODE BEGIN PM */

/* USER CODE END PM */

/* Private variables ---------------------------------------------------------*/
ADC_HandleTypeDef hadc1;

TIM_HandleTypeDef htim9;

/* USER CODE BEGIN PV */
extern USBD_HandleTypeDef hUsbDeviceFS;
extern volatile char usb_linea[64];        // los llena CDC_Receive_FS (usbd_cdc_if)
extern volatile uint8_t usb_linea_lista;

// Periféricos
ADC_Driver adc(&hadc1);
PWM_Driver bomba(&htim9, TIM_CHANNEL_1, 96000000);   // TIM9 cuenta a 96 MHz

// Tipos de planta: humedad mínima (%) para considerarla HIDRATADA
struct Planta {
	const char *nombre;
	uint8_t umbral;
};
const Planta plantas[] = {
	{"CACTUS",    15},   // casi no necesita agua
	{"SUCULENTA", 25},
	{"ALBAHACA",  45},
	{"HELECHO",   70},   // le gusta la tierra siempre húmeda
};
const uint8_t NUM_PLANTAS = sizeof(plantas) / sizeof(plantas[0]);
uint8_t planta = 1;           // planta seleccionada (índice en la tabla): SUCULENTA

// Calibración del sensor (raw = voltaje * 4095 / 3.3)
#define ADC_SECO_DEF   3226   // 2.60 V: sensor al aire (seco)
#define ADC_MOJADO_DEF 1737   // 1.40 V: sensor en agua
uint16_t adc_seco = ADC_SECO_DEF;
uint16_t adc_mojado = ADC_MOJADO_DEF;

// Estado del sistema
uint16_t humedad_raw = 0;
uint8_t humedad_pct = 0;
bool hidratada = false;       // ÚNICO estado: decide LEDs y bomba (false = SECA)
uint8_t duty_riego = 80;      // % de PWM con el que riega la bomba
// Modo de funcionamiento
enum Modo { AUTOMATICO, PRUEBA };
Modo modo = AUTOMATICO;       // AUTOMATICO: manda el sensor | PRUEBA: manda la terminal USB
uint32_t prueba_hasta = 0;    // fin de la prueba de bomba de 2 s (0 = bomba de prueba apagada)
uint32_t stream_ms = 0;       // 0 = sin envío periódico

static char tx_buffer[128];   // debe existir hasta que el USB termine de enviar
/* USER CODE END PV */

/* Private function prototypes -----------------------------------------------*/
void SystemClock_Config(void);
static void MX_GPIO_Init(void);
static void MX_ADC1_Init(void);
static void MX_TIM9_Init(void);
/* USER CODE BEGIN PFP */
void USB_Enviar(const char *texto);
void LeerHumedad(void);
void ActualizarEstado(void);
void ControlBomba(void);
void EstadoPrueba(void);
void Leds(bool seca, bool hidratada_on);
void ProcesarComando(char *linea);
/* USER CODE END PFP */

/* Private user code ---------------------------------------------------------*/
/* USER CODE BEGIN 0 */

// Envía una línea por USB. Espera como máximo 20 ms a que termine el envío anterior.
void USB_Enviar(const char *texto) {
	if (hUsbDeviceFS.dev_state != USBD_STATE_CONFIGURED)
		return;                                   // no hay PC conectado
	USBD_CDC_HandleTypeDef *hcdc = (USBD_CDC_HandleTypeDef *)hUsbDeviceFS.pClassData;
	if (hcdc == NULL)
		return;
	uint32_t inicio = HAL_GetTick();
	while (hcdc->TxState != 0) {
		if (HAL_GetTick() - inicio > 20)
			return;                               // nadie está leyendo: se descarta
	}
	int n = snprintf(tx_buffer, sizeof(tx_buffer), "%s\r\n", texto);
	CDC_Transmit_FS((uint8_t *)tx_buffer, (uint16_t)n);
}

// Lee el sensor y lo convierte a % (0 = seco, 100 = mojado)
void LeerHumedad(void) {
	uint16_t valor;
	if (adc.LecturaMonoCanal(CANAL_HUMEDAD, valor) != HAL_OK)
		return;
	humedad_raw = valor;

	// El sensor da MÁS voltaje cuando está más SECO
	int32_t rango = (int32_t)adc_seco - (int32_t)adc_mojado;
	if (rango <= 0) {
		humedad_pct = 0;
		return;
	}
	int32_t pct = ((int32_t)adc_seco - (int32_t)valor) * 100 / rango;
	if (pct < 0) pct = 0;
	if (pct > 100) pct = 100;
	humedad_pct = (uint8_t)pct;
}

// Escribe los dos LEDs: A6 = seca, A5 = hidratada
void Leds(bool seca, bool hidratada_on) {
	HAL_GPIO_WritePin(LED_SECA_PORT, LED_SECA_PIN, seca ? GPIO_PIN_SET : GPIO_PIN_RESET);
	HAL_GPIO_WritePin(LED_HIDRATADA_PORT, LED_HIDRATADA_PIN, hidratada_on ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

// MODO AUTOMATICO: decide si la planta está SECA o HIDRATADA y enciende el LED que corresponde
//   humedad >= umbral                -> HIDRATADA
//   humedad <  umbral - HISTERESIS   -> SECA
//   entre los dos                    -> se queda como estaba (evita parpadeos por ruido)
void ActualizarEstado(void) {
	uint8_t umbral = plantas[planta].umbral;
	bool nuevo = hidratada;
	if (humedad_pct >= umbral)
		nuevo = true;
	else if (humedad_pct + HISTERESIS < umbral)
		nuevo = false;

	Leds(!nuevo, nuevo);

	if (nuevo != hidratada) {                     // avisa a la GUI solo cuando cambia
		hidratada = nuevo;
		USB_Enviar(hidratada ? "EVT HIDRATADA" : "EVT SECA");
	}
}

// MODO AUTOMATICO: la bomba sigue al mismo estado que los LEDs
// SECA (A6) -> riega | HIDRATADA (A5) -> apagada
void ControlBomba(void) {
	uint8_t duty = hidratada ? 0 : duty_riego;
	if (duty != bomba.GetDuty())
		bomba.SetDuty(duty);
}

// MODO PRUEBA: el sensor no controla nada. La bomba y los LEDs solo cambian
// con los comandos B y LED; aquí solo se apaga la bomba al terminar los 2 s.
void EstadoPrueba(void) {
	if (prueba_hasta != 0 && (int32_t)(HAL_GetTick() - prueba_hasta) >= 0) {
		prueba_hasta = 0;
		bomba.SetDuty(0);
		USB_Enviar("EVT FIN_PRUEBA");
	}
}

// Interpreta un comando recibido por USB
void ProcesarComando(char *linea) {
	char respuesta[120];
	for (char *p = linea; *p; p++)
		*p = (char)toupper((unsigned char)*p);           // acepta minúsculas

	char *cmd = strtok(linea, " ");
	char *a1 = strtok(NULL, " ");
	char *a2 = strtok(NULL, " ");
	char *a3 = strtok(NULL, " ");
	char *a4 = strtok(NULL, " ");
	if (cmd == NULL)
		return;

	if (strcmp(cmd, "PING") == 0) {
		USB_Enviar("OK PONG");
	}
	else if (strcmp(cmd, "HUM") == 0) {                   // HUM -> lectura cruda, mV y %
		snprintf(respuesta, sizeof(respuesta), "OK %u %lu %u",
				humedad_raw, (unsigned long)adc.Milivoltios(humedad_raw), humedad_pct);
		USB_Enviar(respuesta);
	}
	else if (strcmp(cmd, "ESTADO") == 0) {
		snprintf(respuesta, sizeof(respuesta),
				"OK MODO=%s PLANTA=%s UMBRAL=%u HUM=%u RAW=%u ESTADO=%s BOMBA=%u FREQ=%lu",
				modo == PRUEBA ? "PRUEBA" : "AUTO", plantas[planta].nombre, plantas[planta].umbral, humedad_pct, humedad_raw,
				(humedad_pct >= plantas[planta].umbral) ? "HIDRATADA" : "SECA", bomba.GetDuty(),
				(unsigned long)bomba.GetFrecuencia());
		USB_Enviar(respuesta);
	}
	else if (strcmp(cmd, "PLANTAS") == 0) {               // lista los tipos disponibles
		int n = snprintf(respuesta, sizeof(respuesta), "OK");
		for (uint8_t i = 0; i < NUM_PLANTAS; i++)
			n += snprintf(respuesta + n, sizeof(respuesta) - n, " %s=%u", plantas[i].nombre, plantas[i].umbral);
		USB_Enviar(respuesta);
	}
	else if (strcmp(cmd, "PLANTA") == 0) {                // PLANTA HELECHO
		if (a1 == NULL) {
			snprintf(respuesta, sizeof(respuesta), "OK %s %u", plantas[planta].nombre, plantas[planta].umbral);
			USB_Enviar(respuesta);
			return;
		}
		for (uint8_t i = 0; i < NUM_PLANTAS; i++) {
			if (strcmp(a1, plantas[i].nombre) == 0) {
				planta = i;
				snprintf(respuesta, sizeof(respuesta), "OK %s %u", plantas[i].nombre, plantas[i].umbral);
				USB_Enviar(respuesta);
				return;
			}
		}
		USB_Enviar("ERR PLANTA (usa PLANTAS para ver la lista)");
	}
	// ---------- Estado de prueba ----------
	else if (strcmp(cmd, "PRUEBA") == 0) {                // entra al modo de prueba
		modo = PRUEBA;
		prueba_hasta = 0;
		bomba.SetDuty(0);                                 // todo apagado al entrar
		Leds(false, false);
		USB_Enviar("OK MODO PRUEBA. Comandos: B | LED SECA | LED HIDRATADA | LED AMBOS | LED OFF | AUTO");
	}
	else if (strcmp(cmd, "AUTO") == 0) {                  // sale de la prueba: vuelve a mandar el sensor
		modo = AUTOMATICO;
		prueba_hasta = 0;
		ActualizarEstado();                               // LEDs y bomba según la humedad actual
		ControlBomba();
		USB_Enviar("OK MODO AUTOMATICO");
	}
	else if (strcmp(cmd, "B") == 0 || strcmp(cmd, "LED") == 0) {
		if (modo != PRUEBA) {
			USB_Enviar("ERR ENTRA PRIMERO CON PRUEBA");
			return;
		}
		if (cmd[0] == 'B') {                              // B: bomba 2 s
			prueba_hasta = HAL_GetTick() + TIEMPO_PRUEBA_MS;
			if (prueba_hasta == 0) prueba_hasta = 1;      // 0 significa "apagada"
			bomba.SetDuty(duty_riego);
			USB_Enviar("OK BOMBA 2 s");
		}
		else if (a1 != NULL && strcmp(a1, "SECA") == 0)      { Leds(true,  false); USB_Enviar("OK LED SECA (A6)"); }
		else if (a1 != NULL && strcmp(a1, "HIDRATADA") == 0) { Leds(false, true);  USB_Enviar("OK LED HIDRATADA (A5)"); }
		else if (a1 != NULL && strcmp(a1, "AMBOS") == 0)     { Leds(true,  true);  USB_Enviar("OK LED AMBOS"); }
		else if (a1 != NULL && strcmp(a1, "OFF") == 0)       { Leds(false, false); USB_Enviar("OK LED OFF"); }
		else USB_Enviar("ERR LED (SECA, HIDRATADA, AMBOS u OFF)");
	}
	else if (strcmp(cmd, "PWM") == 0 && a1 != NULL && a2 != NULL) {
		// PWM FREQ 1000 | PWM DUTY 60 | PWM FREQ 1000 DUTY 60  (DUTY = potencia de riego)
		char *claves[2] = {a1, a3};
		char *valores[2] = {a2, a4};
		for (int i = 0; i < 2; i++) {
			if (claves[i] == NULL) break;
			if (valores[i] == NULL) { USB_Enviar("ERR ARGUMENTO"); return; }
			long v = strtol(valores[i], NULL, 10);
			if (strcmp(claves[i], "FREQ") == 0) {
				if (!bomba.SetFrecuencia((uint32_t)v)) { USB_Enviar("ERR FREQ (100-20000)"); return; }
			} else if (strcmp(claves[i], "DUTY") == 0) {
				if (v < 0 || v > 100) { USB_Enviar("ERR DUTY (0-100)"); return; }
				duty_riego = (uint8_t)v;
				if (bomba.GetDuty() != 0) bomba.SetDuty(duty_riego);   // si está regando, se nota ya
			} else {
				USB_Enviar("ERR ARGUMENTO");
				return;
			}
		}
		USB_Enviar("OK");
	}
	else if (strcmp(cmd, "CAL") == 0) {                   // CAL | CAL SECO | CAL MOJADO | CAL RESET
		uint16_t seco = adc_seco, mojado = adc_mojado;
		if (a1 == NULL) { }                               // solo consulta los valores
		else if (strcmp(a1, "SECO") == 0) seco = humedad_raw;
		else if (strcmp(a1, "MOJADO") == 0) mojado = humedad_raw;
		else if (strcmp(a1, "RESET") == 0) { seco = ADC_SECO_DEF; mojado = ADC_MOJADO_DEF; }
		else { USB_Enviar("ERR ARGUMENTO"); return; }
		if (seco < mojado + 300) {                        // seco debe dar bastante más que mojado
			USB_Enviar("ERR CAL (seco debe ser mayor que mojado; usa CAL RESET)");
			return;
		}
		adc_seco = seco;
		adc_mojado = mojado;
		snprintf(respuesta, sizeof(respuesta), "OK SECO=%u MOJADO=%u", adc_seco, adc_mojado);
		USB_Enviar(respuesta);
	}
	else if (strcmp(cmd, "STREAM") == 0 && a1 != NULL) {  // STREAM 500 | STREAM 0
		long ms = strtol(a1, NULL, 10);
		if (ms != 0 && (ms < 100 || ms > 5000)) { USB_Enviar("ERR ARGUMENTO (0 o 100-5000)"); return; }
		stream_ms = (uint32_t)ms;
		USB_Enviar("OK");
	}
	else {
		USB_Enviar("ERR COMANDO");
	}
}
/* USER CODE END 0 */

/**
  * @brief  The application entry point.
  * @retval int
  */
int main(void)
{

  /* USER CODE BEGIN 1 */

  /* USER CODE END 1 */

  /* MCU Configuration--------------------------------------------------------*/

  /* Reset of all peripherals, Initializes the Flash interface and the Systick. */
  HAL_Init();

  /* USER CODE BEGIN Init */

  /* USER CODE END Init */

  /* Configure the system clock */
  SystemClock_Config();

  /* USER CODE BEGIN SysInit */

  /* USER CODE END SysInit */

  /* Initialize all configured peripherals */
  MX_GPIO_Init();
  MX_ADC1_Init();
  MX_TIM9_Init();
  MX_USB_DEVICE_Init();
  /* USER CODE BEGIN 2 */
  bomba.Iniciar();              // PWM a 1 kHz y 0 %

  uint32_t t_sensor = 0;
  uint32_t t_stream = 0;
  /* USER CODE END 2 */

  /* Infinite loop */
  /* USER CODE BEGIN WHILE */
  while (1)
  {
    /* USER CODE END WHILE */

    /* USER CODE BEGIN 3 */
	uint32_t ahora = HAL_GetTick();

	// 1. Comando recibido por USB
	if (usb_linea_lista) {
		char linea[64];
		uint8_t i = 0;
		while (i < sizeof(linea) - 1 && usb_linea[i] != '\0') {
			linea[i] = usb_linea[i];
			i++;
		}
		linea[i] = '\0';
		usb_linea_lista = 0;          // ya se puede recibir el siguiente
		ProcesarComando(linea);
	}

	// 2. Sensor cada 200 ms; en modo AUTOMATICO también LEDs y bomba
	if (ahora - t_sensor >= 200) {
		t_sensor = ahora;
		LeerHumedad();
		if (modo == AUTOMATICO) {
			ActualizarEstado();
			ControlBomba();
		}
	}

	// 3. Modo PRUEBA: controla el fin de la prueba de bomba de 2 s
	if (modo == PRUEBA) {
		EstadoPrueba();
	}

	// 4. Envío periódico para graficar en la GUI
	if (stream_ms > 0 && ahora - t_stream >= stream_ms) {
		t_stream = ahora;
		char dato[48];
		snprintf(dato, sizeof(dato), "DATA %u %lu %u %u", humedad_raw,
				(unsigned long)adc.Milivoltios(humedad_raw), humedad_pct, bomba.GetDuty());
		USB_Enviar(dato);
	}
  }
  /* USER CODE END 3 */
}

/**
  * @brief System Clock Configuration
  * @retval None
  */
void SystemClock_Config(void)
{
  RCC_OscInitTypeDef RCC_OscInitStruct = {0};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

  /** Configure the main internal regulator output voltage
  */
  __HAL_RCC_PWR_CLK_ENABLE();
  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);

  /** Initializes the RCC Oscillators according to the specified parameters
  * in the RCC_OscInitTypeDef structure.
  */
  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSE;
  RCC_OscInitStruct.HSEState = RCC_HSE_ON;
  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;
  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSE;
  RCC_OscInitStruct.PLL.PLLM = 25;
  RCC_OscInitStruct.PLL.PLLN = 192;
  RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV2;
  RCC_OscInitStruct.PLL.PLLQ = 4;
  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK)
  {
    Error_Handler();
  }

  /** Initializes the CPU, AHB and APB buses clocks
  */
  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK|RCC_CLOCKTYPE_SYSCLK
                              |RCC_CLOCKTYPE_PCLK1|RCC_CLOCKTYPE_PCLK2;
  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV1;
  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV2;
  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV1;

  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_3) != HAL_OK)
  {
    Error_Handler();
  }
}

/**
  * @brief ADC1 Initialization Function
  * @param None
  * @retval None
  */
static void MX_ADC1_Init(void)
{

  /* USER CODE BEGIN ADC1_Init 0 */

  /* USER CODE END ADC1_Init 0 */

  ADC_ChannelConfTypeDef sConfig = {0};

  /* USER CODE BEGIN ADC1_Init 1 */

  /* USER CODE END ADC1_Init 1 */

  /** Configure the global features of the ADC (Clock, Resolution, Data Alignment and number of conversion)
  */
  hadc1.Instance = ADC1;
  hadc1.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV4;
  hadc1.Init.Resolution = ADC_RESOLUTION_12B;
  hadc1.Init.ScanConvMode = DISABLE;
  hadc1.Init.ContinuousConvMode = DISABLE;
  hadc1.Init.DiscontinuousConvMode = DISABLE;
  hadc1.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_NONE;
  hadc1.Init.ExternalTrigConv = ADC_SOFTWARE_START;
  hadc1.Init.DataAlign = ADC_DATAALIGN_RIGHT;
  hadc1.Init.NbrOfConversion = 1;
  hadc1.Init.DMAContinuousRequests = DISABLE;
  hadc1.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
  if (HAL_ADC_Init(&hadc1) != HAL_OK)
  {
    Error_Handler();
  }

  /** Configure for the selected ADC regular channel its corresponding rank in the sequencer and its sample time.
  */
  sConfig.Channel = ADC_CHANNEL_1;
  sConfig.Rank = 1;
  sConfig.SamplingTime = ADC_SAMPLETIME_3CYCLES;
  if (HAL_ADC_ConfigChannel(&hadc1, &sConfig) != HAL_OK)
  {
    Error_Handler();
  }
  /* USER CODE BEGIN ADC1_Init 2 */

  /* USER CODE END ADC1_Init 2 */

}

/**
  * @brief TIM9 Initialization Function
  * @param None
  * @retval None
  */
static void MX_TIM9_Init(void)
{

  /* USER CODE BEGIN TIM9_Init 0 */

  /* USER CODE END TIM9_Init 0 */

  TIM_ClockConfigTypeDef sClockSourceConfig = {0};
  TIM_OC_InitTypeDef sConfigOC = {0};

  /* USER CODE BEGIN TIM9_Init 1 */

  /* USER CODE END TIM9_Init 1 */
  htim9.Instance = TIM9;
  htim9.Init.Prescaler = 95;
  htim9.Init.CounterMode = TIM_COUNTERMODE_UP;
  htim9.Init.Period = 999;
  htim9.Init.ClockDivision = TIM_CLOCKDIVISION_DIV1;
  htim9.Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_ENABLE;
  if (HAL_TIM_Base_Init(&htim9) != HAL_OK)
  {
    Error_Handler();
  }
  sClockSourceConfig.ClockSource = TIM_CLOCKSOURCE_INTERNAL;
  if (HAL_TIM_ConfigClockSource(&htim9, &sClockSourceConfig) != HAL_OK)
  {
    Error_Handler();
  }
  if (HAL_TIM_PWM_Init(&htim9) != HAL_OK)
  {
    Error_Handler();
  }
  sConfigOC.OCMode = TIM_OCMODE_PWM1;
  sConfigOC.Pulse = 0;
  sConfigOC.OCPolarity = TIM_OCPOLARITY_HIGH;
  sConfigOC.OCFastMode = TIM_OCFAST_DISABLE;
  if (HAL_TIM_PWM_ConfigChannel(&htim9, &sConfigOC, TIM_CHANNEL_1) != HAL_OK)
  {
    Error_Handler();
  }
  /* USER CODE BEGIN TIM9_Init 2 */

  /* USER CODE END TIM9_Init 2 */
  HAL_TIM_MspPostInit(&htim9);

}

/**
  * @brief GPIO Initialization Function
  * @param None
  * @retval None
  */
static void MX_GPIO_Init(void)
{
  GPIO_InitTypeDef GPIO_InitStruct = {0};
  /* USER CODE BEGIN MX_GPIO_Init_1 */

  /* USER CODE END MX_GPIO_Init_1 */

  /* GPIO Ports Clock Enable */
  __HAL_RCC_GPIOH_CLK_ENABLE();
  __HAL_RCC_GPIOA_CLK_ENABLE();

  /*Configure GPIO pin Output Level */
  HAL_GPIO_WritePin(GPIOA, Hidratado_Pin|Seco_Pin, GPIO_PIN_RESET);

  /*Configure GPIO pins : Hidratado_Pin Seco_Pin */
  GPIO_InitStruct.Pin = Hidratado_Pin|Seco_Pin;
  GPIO_InitStruct.Mode = GPIO_MODE_OUTPUT_PP;
  GPIO_InitStruct.Pull = GPIO_NOPULL;
  GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
  HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);

  /* USER CODE BEGIN MX_GPIO_Init_2 */

  /* USER CODE END MX_GPIO_Init_2 */
}

/* USER CODE BEGIN 4 */

/* USER CODE END 4 */

/**
  * @brief  This function is executed in case of error occurrence.
  * @retval None
  */
void Error_Handler(void)
{
  /* USER CODE BEGIN Error_Handler_Debug */
  /* User can add his own implementation to report the HAL error return state */
  __disable_irq();
  while (1)
  {
  }
  /* USER CODE END Error_Handler_Debug */
}
#ifdef USE_FULL_ASSERT
/**
  * @brief  Reports the name of the source file and the source line number
  *         where the assert_param error has occurred.
  * @param  file: pointer to the source file name
  * @param  line: assert_param error line source number
  * @retval None
  */
void assert_failed(uint8_t *file, uint32_t line)
{
  /* USER CODE BEGIN 6 */
  /* User can add his own implementation to report the file name and line number,
     ex: printf("Wrong parameters value: file %s on line %d\r\n", file, line) */
  /* USER CODE END 6 */
}
#endif /* USE_FULL_ASSERT */
