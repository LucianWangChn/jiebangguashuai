/*
 * WS63 smart-light peripheral smoke test for the HiHope colorful-light board.
 */

#include "pinctrl.h"
#include "gpio.h"
#include "soc_osal.h"
#include "app_init.h"

#define SMART_LIGHT_TASK_PRIO 24
#define SMART_LIGHT_TASK_STACK_SIZE 0x1000
#define SMART_LIGHT_POLL_INTERVAL_MS 50
#define SMART_LIGHT_SELF_TEST_INTERVAL_MS 250

typedef struct {
    gpio_level_t accepted;
    gpio_level_t candidate;
    uint8_t candidate_count;
} debounced_input_t;

static void set_leds(gpio_level_t red, gpio_level_t green, gpio_level_t blue)
{
    uapi_gpio_set_val(CONFIG_SMART_LIGHT_SMOKE_RED_PIN, red);
    uapi_gpio_set_val(CONFIG_SMART_LIGHT_SMOKE_GREEN_PIN, green);
    uapi_gpio_set_val(CONFIG_SMART_LIGHT_SMOKE_BLUE_PIN, blue);
}

static void init_output(uint8_t pin)
{
    uapi_pin_set_mode(pin, HAL_PIO_FUNC_GPIO);
    uapi_gpio_set_dir(pin, GPIO_DIRECTION_OUTPUT);
    uapi_gpio_set_val(pin, GPIO_LEVEL_LOW);
}

static void init_input(uint8_t pin)
{
    uapi_pin_set_mode(pin, HAL_PIO_FUNC_GPIO);
    uapi_gpio_set_dir(pin, GPIO_DIRECTION_INPUT);
}

static void run_led_self_test(void)
{
    set_leds(GPIO_LEVEL_HIGH, GPIO_LEVEL_LOW, GPIO_LEVEL_LOW);
    osal_msleep(SMART_LIGHT_SELF_TEST_INTERVAL_MS);
    set_leds(GPIO_LEVEL_LOW, GPIO_LEVEL_HIGH, GPIO_LEVEL_LOW);
    osal_msleep(SMART_LIGHT_SELF_TEST_INTERVAL_MS);
    set_leds(GPIO_LEVEL_LOW, GPIO_LEVEL_LOW, GPIO_LEVEL_HIGH);
    osal_msleep(SMART_LIGHT_SELF_TEST_INTERVAL_MS);
    set_leds(GPIO_LEVEL_LOW, GPIO_LEVEL_LOW, GPIO_LEVEL_LOW);
}

static bool update_debounced_input(debounced_input_t *input, gpio_level_t sample)
{
    if (sample != input->candidate) {
        input->candidate = sample;
        input->candidate_count = 1;
        return false;
    }
    if (input->candidate_count < CONFIG_SMART_LIGHT_SMOKE_DEBOUNCE_SAMPLES) {
        input->candidate_count++;
    }
    if (input->candidate_count >= CONFIG_SMART_LIGHT_SMOKE_DEBOUNCE_SAMPLES && input->accepted != sample) {
        input->accepted = sample;
        return true;
    }
    return false;
}

static bool is_bright(gpio_level_t light_level)
{
#if defined(CONFIG_SMART_LIGHT_SMOKE_LIGHT_HIGH_IS_BRIGHT)
    return light_level == GPIO_LEVEL_HIGH;
#else
    return light_level == GPIO_LEVEL_LOW;
#endif
}

static void apply_state(gpio_level_t pir_level, gpio_level_t light_level)
{
    bool motion = pir_level == GPIO_LEVEL_HIGH;
    bool bright = is_bright(light_level);
    bool light_on = motion && !bright;
    gpio_level_t output = light_on ? GPIO_LEVEL_HIGH : GPIO_LEVEL_LOW;
    set_leds(output, output, output);
    osal_printk("SMART_LIGHT_STATE,pir=%u,bright=%u,light_on=%u\r\n", motion, bright, light_on);
}

static int smart_light_task(const char *arg)
{
    unused(arg);
    init_input(CONFIG_SMART_LIGHT_SMOKE_PIR_PIN);
    init_input(CONFIG_SMART_LIGHT_SMOKE_SENSOR_PIN);
    init_output(CONFIG_SMART_LIGHT_SMOKE_RED_PIN);
    init_output(CONFIG_SMART_LIGHT_SMOKE_GREEN_PIN);
    init_output(CONFIG_SMART_LIGHT_SMOKE_BLUE_PIN);

    osal_printk("SMART_LIGHT_BOOT,v0.1.0,pir_pin=%u,light_pin=%u,red_pin=%u,green_pin=%u,blue_pin=%u\r\n",
        CONFIG_SMART_LIGHT_SMOKE_PIR_PIN, CONFIG_SMART_LIGHT_SMOKE_SENSOR_PIN,
        CONFIG_SMART_LIGHT_SMOKE_RED_PIN, CONFIG_SMART_LIGHT_SMOKE_GREEN_PIN,
        CONFIG_SMART_LIGHT_SMOKE_BLUE_PIN);
    run_led_self_test();

    gpio_level_t pir_sample = uapi_gpio_get_val(CONFIG_SMART_LIGHT_SMOKE_PIR_PIN);
    gpio_level_t light_sample = uapi_gpio_get_val(CONFIG_SMART_LIGHT_SMOKE_SENSOR_PIN);
    debounced_input_t pir = { pir_sample, pir_sample, CONFIG_SMART_LIGHT_SMOKE_DEBOUNCE_SAMPLES };
    debounced_input_t light = { light_sample, light_sample, CONFIG_SMART_LIGHT_SMOKE_DEBOUNCE_SAMPLES };
    apply_state(pir.accepted, light.accepted);

    while (1) {
        bool pir_changed = update_debounced_input(&pir, uapi_gpio_get_val(CONFIG_SMART_LIGHT_SMOKE_PIR_PIN));
        bool light_changed = update_debounced_input(&light, uapi_gpio_get_val(CONFIG_SMART_LIGHT_SMOKE_SENSOR_PIN));
        if (pir_changed || light_changed) {
            apply_state(pir.accepted, light.accepted);
        }
        osal_msleep(SMART_LIGHT_POLL_INTERVAL_MS);
    }
    return 0;
}

static void smart_light_entry(void)
{
    osal_task *task_handle = NULL;
    osal_kthread_lock();
    task_handle = osal_kthread_create((osal_kthread_handler)smart_light_task, 0, "SmartLightSmokeTask",
        SMART_LIGHT_TASK_STACK_SIZE);
    if (task_handle != NULL) {
        osal_kthread_set_priority(task_handle, SMART_LIGHT_TASK_PRIO);
        osal_kfree(task_handle);
    }
    osal_kthread_unlock();
}

app_run(smart_light_entry);
