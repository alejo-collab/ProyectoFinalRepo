/*
 * ADC_Driver.h
 *
 *  Lectura simple de un canal del ADC por software (sin DMA).
 *  Basado en el ADC_Driver original de Alejandro.
 */
#ifndef ADC_DRIVER_H_
#define ADC_DRIVER_H_

#include "main.h"

class ADC_Driver {
public:
	ADC_Driver(ADC_HandleTypeDef *adc, uint32_t vref_mv = 3300);

	// Configura el canal, convierte una vez y devuelve el valor (0..4095)
	HAL_StatusTypeDef LecturaMonoCanal(uint32_t canal, uint16_t &valor);

	// Convierte una lectura a milivoltios (0..3300 mV)
	uint32_t Milivoltios(uint16_t valor);

private:
	ADC_HandleTypeDef *hadc;
	uint32_t vref_mv;
};

#endif /* ADC_DRIVER_H_ */
