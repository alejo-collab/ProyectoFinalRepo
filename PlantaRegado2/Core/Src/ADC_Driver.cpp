/*
 * ADC_Driver.cpp
 */
#include "ADC_Driver.h"

ADC_Driver::ADC_Driver(ADC_HandleTypeDef *adc, uint32_t vref_mv)
	: hadc(adc), vref_mv(vref_mv)
{
}

HAL_StatusTypeDef ADC_Driver::LecturaMonoCanal(uint32_t canal, uint16_t &valor) {
	ADC_ChannelConfTypeDef c = {0};
	c.Channel = canal;
	c.Rank = 1;
	c.SamplingTime = ADC_SAMPLETIME_28CYCLES;

	HAL_StatusTypeDef estado = HAL_ADC_ConfigChannel(hadc, &c);
	if (estado != HAL_OK)
		return estado;

	estado = HAL_ADC_Start(hadc);
	if (estado != HAL_OK)
		return estado;

	estado = HAL_ADC_PollForConversion(hadc, 10);   // la conversión tarda microsegundos
	if (estado == HAL_OK)
		valor = (uint16_t)HAL_ADC_GetValue(hadc);

	HAL_ADC_Stop(hadc);
	return estado;
}

uint32_t ADC_Driver::Milivoltios(uint16_t valor) {
	return ((uint32_t)valor * vref_mv) / 4095U;
}
