/*
 * PWM_Driver.cpp
 *
 *  Frecuencia PWM = reloj / ((PSC + 1) * (ARR + 1))
 *  Ciclo útil     = CCR / (ARR + 1)
 */
#include "PWM_Driver.h"

PWM_Driver::PWM_Driver(TIM_HandleTypeDef *tim, uint32_t canal, uint32_t reloj_hz)
	: tim(tim), canal(canal), reloj_hz(reloj_hz), frecuencia(1000), duty(0)
{
}

void PWM_Driver::Iniciar() {
	SetFrecuencia(1000);
	SetDuty(0);
	HAL_TIM_PWM_Start(tim, canal);
}

bool PWM_Driver::SetFrecuencia(uint32_t hz) {
	if (hz < 100 || hz > 20000)
		return false;

	uint32_t cuentas = reloj_hz / hz;                  // cuentas por periodo sin prescaler
	uint32_t psc = (cuentas + 65535U) / 65536U;        // menor prescaler que deja ARR <= 65535
	if (psc == 0)
		psc = 1;
	uint32_t arr = cuentas / psc - 1U;

	__HAL_TIM_SET_PRESCALER(tim, psc - 1U);
	__HAL_TIM_SET_AUTORELOAD(tim, arr);
	frecuencia = hz;
	SetDuty(duty);                                     // recalcula CCR con el nuevo ARR
	tim->Instance->EGR = TIM_EGR_UG;                   // aplica PSC y ARR de inmediato
	return true;
}

bool PWM_Driver::SetDuty(uint8_t porcentaje) {
	if (porcentaje > 100)
		return false;
	uint32_t arr = __HAL_TIM_GET_AUTORELOAD(tim);
	uint32_t ccr = ((arr + 1U) * porcentaje) / 100U;
	__HAL_TIM_SET_COMPARE(tim, canal, ccr);
	duty = porcentaje;
	return true;
}

uint32_t PWM_Driver::GetFrecuencia() {
	return frecuencia;
}

uint8_t PWM_Driver::GetDuty() {
	return duty;
}
