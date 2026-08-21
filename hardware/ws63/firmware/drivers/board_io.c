#include "board_io.h"

#include "gpio.h"
#include "pinctrl.h"
#include "soc_osal.h"

#define SELF_TEST_STEP_MS 250

static int set_rgb(gpio_level_t red, gpio_level_t green, gpio_level_t blue)
{
    errcode_t red_result = uapi_gpio_set_val(CONFIG_SMART_ROOM_RED_PIN, red);
    errcode_t green_result = uapi_gpio_set_val(CONFIG_SMART_ROOM_GREEN_PIN, green);
    errcode_t blue_result = uapi_gpio_set_val(CONFIG_SMART_ROOM_BLUE_PIN, blue);
    return (red_result == ERRCODE_SUCC && green_result == ERRCODE_SUCC && blue_result == ERRCODE_SUCC) ? 0 : -1;
}

static int init_input(pin_t pin, pin_pull_t pull)
{
    if (uapi_pin_set_mode(pin, HAL_PIO_FUNC_GPIO) != ERRCODE_SUCC ||
        uapi_pin_set_pull(pin, pull) != ERRCODE_SUCC ||
        uapi_gpio_set_dir(pin, GPIO_DIRECTION_INPUT) != ERRCODE_SUCC) {
        return -1;
    }
    return 0;
}

static int init_output(pin_t pin)
{
    if (uapi_pin_set_mode(pin, HAL_PIO_FUNC_GPIO) != ERRCODE_SUCC ||
        uapi_gpio_set_dir(pin, GPIO_DIRECTION_OUTPUT) != ERRCODE_SUCC ||
        uapi_gpio_set_val(pin, GPIO_LEVEL_LOW) != ERRCODE_SUCC) {
        return -1;
    }
    return 0;
}

int board_io_init(void)
{
    int result = 0;
    result |= init_input(CONFIG_SMART_ROOM_PIR_PIN, PIN_PULL_TYPE_DOWN);
    result |= init_input(CONFIG_SMART_ROOM_LIGHT_SENSOR_PIN, PIN_PULL_TYPE_DISABLE);
    result |= init_output(CONFIG_SMART_ROOM_RED_PIN);
    result |= init_output(CONFIG_SMART_ROOM_GREEN_PIN);
    result |= init_output(CONFIG_SMART_ROOM_BLUE_PIN);
    return result == 0 ? 0 : -1;
}

void board_io_self_test(void)
{
    (void)set_rgb(GPIO_LEVEL_HIGH, GPIO_LEVEL_LOW, GPIO_LEVEL_LOW);
    osal_msleep(SELF_TEST_STEP_MS);
    (void)set_rgb(GPIO_LEVEL_LOW, GPIO_LEVEL_HIGH, GPIO_LEVEL_LOW);
    osal_msleep(SELF_TEST_STEP_MS);
    (void)set_rgb(GPIO_LEVEL_LOW, GPIO_LEVEL_LOW, GPIO_LEVEL_HIGH);
    osal_msleep(SELF_TEST_STEP_MS);
    (void)set_rgb(GPIO_LEVEL_HIGH, GPIO_LEVEL_HIGH, GPIO_LEVEL_HIGH);
    osal_msleep(SELF_TEST_STEP_MS);
    (void)set_rgb(GPIO_LEVEL_LOW, GPIO_LEVEL_LOW, GPIO_LEVEL_LOW);
}

void board_io_read_inputs(bool *motion_detected, bool *is_bright)
{
    gpio_level_t pir = uapi_gpio_get_val(CONFIG_SMART_ROOM_PIR_PIN);
    gpio_level_t light = uapi_gpio_get_val(CONFIG_SMART_ROOM_LIGHT_SENSOR_PIN);
#if defined(CONFIG_SMART_ROOM_PIR_HIGH_IS_MOTION)
    *motion_detected = pir == GPIO_LEVEL_HIGH;
#else
    *motion_detected = pir == GPIO_LEVEL_LOW;
#endif
#if defined(CONFIG_SMART_ROOM_LIGHT_HIGH_IS_BRIGHT)
    *is_bright = light == GPIO_LEVEL_HIGH;
#else
    *is_bright = light == GPIO_LEVEL_LOW;
#endif
}

int board_io_apply_light(device_power_t power, void *context)
{
    (void)context;
    gpio_level_t level = power == DEVICE_POWER_ON ? GPIO_LEVEL_HIGH : GPIO_LEVEL_LOW;
    return set_rgb(level, level, level);
}
