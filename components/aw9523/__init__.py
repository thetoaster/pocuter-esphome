from esphome import pins
import esphome.codegen as cg
from esphome.components import gpio_expander, i2c
import esphome.config_validation as cv
from esphome.const import (
    CONF_ID,
    CONF_INPUT,
    CONF_INTERRUPT_PIN,
    CONF_OUTPUT,
    CONF_RESET,
)
from esphome.cpp_generator import MockObj
from esphome.types import ConfigType

DOMAIN = "aw9523"

AUTO_LOAD = ["gpio_expander"]
DEPENDENCIES = ["i2c"]
MULTI_CONF = True

aw9523_ns = cg.esphome_ns.namespace("aw9523")

AW9523Component = aw9523_ns.class_("AW9523Component", cg.Component, i2c.I2CDevice)
AW9523GPIOPin = aw9523_ns.class_("AW9523GPIOPin", cg.GPIOPin)

CONF_AW9523 = "aw9523"
CONF_PORT0_PUSH_PULL = "port0_push_pull"

CONFIG_SCHEMA = (
    cv.Schema(
        {
            cv.Required(CONF_ID): cv.declare_id(AW9523Component),
            cv.Optional(CONF_RESET, default=True): cv.boolean,
            cv.Optional(CONF_PORT0_PUSH_PULL, default=True): cv.boolean,
        }
    )
    .extend(gpio_expander.INTERRUPT_EXPANDER_SCHEMA)
    .extend(i2c.i2c_device_schema(0x58))
)


async def to_code(config: ConfigType) -> None:
    var = await i2c.new_i2c_component(config)
    cg.add(var.set_reset(config[CONF_RESET]))
    cg.add(var.set_port0_push_pull(config[CONF_PORT0_PUSH_PULL]))
    await cg.add_pin(var.set_interrupt_pin, config.get(CONF_INTERRUPT_PIN))


AW9523_PIN_SCHEMA = pins.gpio_base_schema(
    AW9523GPIOPin,
    cv.int_range(min=0, max=15),
    modes=[CONF_INPUT, CONF_OUTPUT],
    mode_validator=pins.gpio_validate_input_xor_output,
    invertible=True,
).extend(
    {
        cv.Required(CONF_AW9523): pins.use_id_or_address(AW9523Component),
    }
)


@pins.PIN_SCHEMA_REGISTRY.register(CONF_AW9523, AW9523_PIN_SCHEMA)
async def aw9523_pin_to_code(config: ConfigType) -> MockObj:
    return await pins.new_parented_pin(config, CONF_AW9523)
