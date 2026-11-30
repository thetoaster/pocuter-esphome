#include "aw9523.h"
#include "esphome/core/helpers.h"
#include "esphome/core/log.h"

namespace esphome::aw9523 {

ESPHOME_LOG_TAG(TAG, "aw9523");

static constexpr uint8_t AW9523_REG_INPUT_PORT0 = 0x00;
static constexpr uint8_t AW9523_REG_INPUT_PORT1 = 0x01;
static constexpr uint8_t AW9523_REG_OUTPUT_PORT0 = 0x02;
static constexpr uint8_t AW9523_REG_OUTPUT_PORT1 = 0x03;
static constexpr uint8_t AW9523_REG_CONFIG_PORT0 = 0x04;
static constexpr uint8_t AW9523_REG_CONFIG_PORT1 = 0x05;
static constexpr uint8_t AW9523_REG_INT_PORT0 = 0x06;
static constexpr uint8_t AW9523_REG_INT_PORT1 = 0x07;
static constexpr uint8_t AW9523_REG_ID = 0x10;
static constexpr uint8_t AW9523_REG_GCR = 0x11;
static constexpr uint8_t AW9523_REG_LED_MODE_PORT0 = 0x12;
static constexpr uint8_t AW9523_REG_LED_MODE_PORT1 = 0x13;
static constexpr uint8_t AW9523_REG_SW_RESET = 0x7F;
static constexpr uint8_t AW9523_CHIP_ID = 0x23;

void AW9523Component::setup() {
  uint8_t chip_id = 0;
  if (!this->read_byte(AW9523_REG_ID, &chip_id)) {
    ESP_LOGE(TAG, "AW9523 not found at 0x%02X", this->address_);
    this->mark_failed(LOG_STR(ESP_LOG_MSG_COMM_FAIL));
    return;
  }
  if (chip_id != AW9523_CHIP_ID) {
    ESP_LOGE(TAG, "Unexpected AW9523 chip ID: 0x%02X (expected 0x%02X)", chip_id, AW9523_CHIP_ID);
    this->mark_failed(LOG_STR("Invalid chip ID"));
    return;
  }

  if (this->reset_) {
    if (!this->write_byte(AW9523_REG_SW_RESET, 0x00)) {
      this->mark_failed(LOG_STR(ESP_LOG_MSG_COMM_FAIL));
      return;
    }
    delay(1);
  }

  if (!this->write_byte(AW9523_REG_LED_MODE_PORT0, 0xFF) || !this->write_byte(AW9523_REG_LED_MODE_PORT1, 0xFF)) {
    this->mark_failed(LOG_STR(ESP_LOG_MSG_COMM_FAIL));
    return;
  }

  uint8_t gcr = this->port0_push_pull_ ? 0x10 : 0x00;
  if (!this->write_byte(AW9523_REG_GCR, gcr)) {
    this->mark_failed(LOG_STR(ESP_LOG_MSG_COMM_FAIL));
    return;
  }

  if (!this->write_byte(AW9523_REG_INT_PORT0, 0xFF) || !this->write_byte(AW9523_REG_INT_PORT1, 0xFF)) {
    this->mark_failed(LOG_STR(ESP_LOG_MSG_COMM_FAIL));
    return;
  }

  uint8_t p0 = 0;
  uint8_t p1 = 0;
  if (!this->read_byte(AW9523_REG_CONFIG_PORT0, &p0) || !this->read_byte(AW9523_REG_CONFIG_PORT1, &p1)) {
    this->mark_failed(LOG_STR(ESP_LOG_MSG_COMM_FAIL));
    return;
  }
  this->mode_mask_ = (uint16_t(p1) << 8) | p0;

  if (!this->read_byte(AW9523_REG_OUTPUT_PORT0, &p0) || !this->read_byte(AW9523_REG_OUTPUT_PORT1, &p1)) {
    this->mark_failed(LOG_STR(ESP_LOG_MSG_COMM_FAIL));
    return;
  }
  this->output_mask_ = (uint16_t(p1) << 8) | p0;

  this->setup_interrupt_pin_();
}

void AW9523Component::dump_config() {
  ESP_LOGCONFIG(TAG,
                "AW9523:\n"
                "  Reset: %s\n"
                "  Port 0 Push-Pull: %s",
                YESNO(this->reset_), YESNO(this->port0_push_pull_));
  LOG_PIN("  Interrupt Pin: ", this->interrupt_pin_);
  LOG_I2C_DEVICE(this)
}

void AW9523Component::pin_mode(uint8_t pin, gpio::Flags flags) {
  if (this->is_failed())
    return;
  if (flags & gpio::FLAG_INPUT) {
    this->mode_mask_ |= (1U << pin);
    this->enable_polling_loop_();
  } else if (flags & gpio::FLAG_OUTPUT) {
    this->mode_mask_ &= ~(1U << pin);
  }
  this->write_port_(AW9523_REG_CONFIG_PORT0, AW9523_REG_CONFIG_PORT1, pin, this->mode_mask_);
}

bool AW9523Component::digital_read_hw(uint8_t pin) {
  if (this->is_failed())
    return false;
  uint8_t data = 0;
  uint8_t reg = pin < 8 ? AW9523_REG_INPUT_PORT0 : AW9523_REG_INPUT_PORT1;
  if (!this->read_byte(reg, &data)) {
    this->status_set_warning(LOG_STR("Failed to read input register"));
    return false;
  }
  if (pin < 8) {
    this->input_mask_ = (this->input_mask_ & 0xFF00) | data;
  } else {
    this->input_mask_ = (this->input_mask_ & 0x00FF) | (uint16_t(data) << 8);
  }
  this->status_clear_warning();
  return true;
}

bool AW9523Component::digital_read_cache(uint8_t pin) { return (this->input_mask_ & (1U << pin)) != 0; }

void AW9523Component::digital_write_hw(uint8_t pin, bool value) {
  if (this->is_failed())
    return;
  uint16_t bit = static_cast<uint16_t>(1U << pin);
  if (((this->output_mask_ & bit) != 0) == value)
    return;
  assign_bits(this->output_mask_, bit, value);
  this->write_port_(AW9523_REG_OUTPUT_PORT0, AW9523_REG_OUTPUT_PORT1, pin, this->output_mask_);
}

bool AW9523Component::write_port_(uint8_t reg_p0, uint8_t reg_p1, uint8_t pin, uint16_t mask) {
  uint8_t reg = pin < 8 ? reg_p0 : reg_p1;
  uint8_t val = pin < 8 ? static_cast<uint8_t>(mask & 0xFF) : static_cast<uint8_t>(mask >> 8);
  return this->status_comm_result(this->write_byte(reg, val), LOG_STR("Failed to write register"));
}

}  // namespace esphome::aw9523

ESPHOME_EXPANDER_PIN_SUMMARY(esphome::aw9523::AW9523Component, "%u via AW9523")
