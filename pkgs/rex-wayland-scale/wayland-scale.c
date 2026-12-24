// Prints the scale of the monitor scaled the most, such as 1.5, as set in the
// Wayland compositor. Prints nothing and exits with 1 if it can't tell.
//
// wl_output only has whole scales, so this compares each monitor's pixels
// with its size in the compositor's layout.
#include <stdio.h>
#include <string.h>
#include <wayland-client.h>

#include "xdg-output-unstable-v1.h"

enum { MAX_OUTPUTS = 32 };

struct output {
	struct wl_output *output;
	int mode_width, mode_height;
	int logical_width, logical_height;
	int whole_scale;
};

static struct output outputs[MAX_OUTPUTS];
static int output_count;
static struct zxdg_output_manager_v1 *manager;

static void on_geometry(void *data, struct wl_output *o, int32_t x, int32_t y, int32_t w, int32_t h,
	int32_t subpixel, const char *make, const char *model, int32_t transform)
{
	(void)data, (void)o, (void)x, (void)y, (void)w, (void)h;
	(void)subpixel, (void)make, (void)model, (void)transform;
}

static void on_mode(
	void *data, struct wl_output *o, uint32_t flags, int32_t w, int32_t h, int32_t refresh)
{
	struct output *output = data;
	(void)o, (void)refresh;
	if (!(flags & WL_OUTPUT_MODE_CURRENT)) return;
	output->mode_width = w;
	output->mode_height = h;
}

static void on_done(void *data, struct wl_output *o)
{
	(void)data, (void)o;
}

static void on_scale(void *data, struct wl_output *o, int32_t scale)
{
	(void)o;
	((struct output *)data)->whole_scale = scale;
}

static const struct wl_output_listener output_listener = {
	.geometry = on_geometry,
	.mode = on_mode,
	.done = on_done,
	.scale = on_scale,
};

static void on_logical_position(void *data, struct zxdg_output_v1 *o, int32_t x, int32_t y)
{
	(void)data, (void)o, (void)x, (void)y;
}

static void on_logical_size(void *data, struct zxdg_output_v1 *o, int32_t w, int32_t h)
{
	struct output *output = data;
	(void)o;
	output->logical_width = w;
	output->logical_height = h;
}

static void on_logical_done(void *data, struct zxdg_output_v1 *o)
{
	(void)data, (void)o;
}

static void on_text(void *data, struct zxdg_output_v1 *o, const char *text)
{
	(void)data, (void)o, (void)text;
}

static const struct zxdg_output_v1_listener logical_listener = {
	.logical_position = on_logical_position,
	.logical_size = on_logical_size,
	.done = on_logical_done,
	.name = on_text,
	.description = on_text,
};

static void on_global(void *data, struct wl_registry *registry, uint32_t name,
	const char *interface, uint32_t version)
{
	(void)data;
	if (!strcmp(interface, wl_output_interface.name) && version >= 2 &&
		output_count < MAX_OUTPUTS) {
		struct output *output = &outputs[output_count++];
		output->output = wl_registry_bind(registry, name, &wl_output_interface, 2);
		wl_output_add_listener(output->output, &output_listener, output);
	} else if (!strcmp(interface, zxdg_output_manager_v1_interface.name)) {
		manager = wl_registry_bind(registry, name, &zxdg_output_manager_v1_interface, 1);
	}
}

static void on_global_remove(void *data, struct wl_registry *registry, uint32_t name)
{
	(void)data, (void)registry, (void)name;
}

static const struct wl_registry_listener registry_listener = {
	.global = on_global,
	.global_remove = on_global_remove,
};

static double scale_of(const struct output *o)
{
	// The longer sides, as a rotated monitor's layout swaps them.
	int pixels = o->mode_width > o->mode_height ? o->mode_width : o->mode_height;
	int logical = o->logical_width > o->logical_height ? o->logical_width : o->logical_height;
	if (pixels > 0 && logical > 0) return (double)pixels / logical;
	return o->whole_scale;
}

int main(void)
{
	struct wl_display *display = wl_display_connect(NULL);
	if (!display) return 1;
	wl_registry_add_listener(wl_display_get_registry(display), &registry_listener, NULL);
	// The globals, then the outputs' own events.
	if (wl_display_roundtrip(display) < 0) return 1;
	for (int i = 0; manager && i < output_count; i++) {
		struct zxdg_output_v1 *logical =
			zxdg_output_manager_v1_get_xdg_output(manager, outputs[i].output);
		zxdg_output_v1_add_listener(logical, &logical_listener, &outputs[i]);
	}
	if (wl_display_roundtrip(display) < 0) return 1;

	double scale = 0;
	for (int i = 0; i < output_count; i++) {
		if (scale_of(&outputs[i]) > scale) scale = scale_of(&outputs[i]);
	}
	if (scale <= 0) return 1;
	printf("%.4f\n", scale);
	return 0;
}
