#pragma once

#include "esphome/components/gpio_expander/cached_gpio_component.h"
#include "esphome/components/gpio_expander/expander_gpio_pin.h"
#include "esphome/components/i2c/i2c.h"
#include "esphome/core/component.h"
#include "esphome/core/hal.h"

namespace esphome::aw9523 {

class AW9523Component final : public gpio_expander::CachedGpioExpanderComponent<uint8_t, 16>, public i2c::I2CDevice {
 public:
  AW9523Component() = default;

  void set_reset(bool reset) { this->reset_ = reset; }
  void set_port0_push_pull(bool push_pull) { this->port0_push_pull_ = push_pull; }

  void setup() override;
  void pin_mode(uint8_t pin, gpio::Flags flags);
  void dump_config() override;

 protected:
  bool digital_read_hw(uint8_t pin) override;
  bool digital_read_cache(uint8_t pin) override;
  void digital_write_hw(uint8_t pin, bool value) override;

  bool write_port_(uint8_t reg_p0, uint8_t reg_p1, uint8_t pin, uint16_t mask);

  uint16_t mode_mask_{0xFFFF};
  uint16_t output_mask_{0x0000};
  uint16_t input_mask_{0x0000};
  bool reset_{true};
  bool port0_push_pull_{true};
};

using AW9523GPIOPin = gpio_expander::ExpanderGPIOPin<AW9523Component>;

}  // namespace esphome::aw9523

ESPHOME_EXPANDER_PIN_SUMMARY_DECL(esphome::aw9523::AW9523Component);
