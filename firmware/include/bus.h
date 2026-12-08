#ifndef BUS_H
#define BUS_H

#include <stdint.h>

void    bus_init(void);
void    bus_idle(void);

uint8_t bus_read(uint16_t addr);
void    bus_write(uint16_t addr, uint8_t data);

void    bus_read_block(uint16_t addr, uint8_t *buf, uint16_t len);
void    bus_write_block(uint16_t addr, const uint8_t *buf, uint16_t len);

#endif
