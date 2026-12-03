/*
 * PWM_Driver.h
 *
 *  Un canal PWM de un timer, con frecuencia y ciclo útil ajustables.
 *  Se usa para la bomba (TIM9_CH1, pin PA2).
 */
#ifndef PWM_DRIVER_H_
#define PWM_DRIVER_H_

#include "main.h"

class PWM_Driver {
public:
	// reloj_hz: frecuencia a la que cuenta el timer (96 MHz para TIM9 con el reloj del proyecto)
	PWM_Driver(TIM_HandleTypeDef *tim, uint32_t canal, uint32_t reloj_hz);

	void Iniciar();                       // arranca el PWM a 1 kHz y 0 %
	bool SetFrecuencia(uint32_t hz);      // 100 .. 20000 Hz
	bool SetDuty(uint8_t porcentaje);     // 0 .. 100 %
	uint32_t GetFrecuencia();
	uint8_t GetDuty();

private:
	TIM_HandleTypeDef *tim;
	uint32_t canal;
	uint32_t reloj_hz;
	uint32_t frecuencia;
	uint8_t duty;
};

#endif /* PWM_DRIVER_H_ */
