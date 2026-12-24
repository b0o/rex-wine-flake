// Reports whether Vulkan finds a GPU, the way Wine will look for one: with
// the same loader and environment. Exits with 0 for a GPU, 2 for software
// rendering only, and 1 for nothing.
#include <vulkan/vulkan.h>

enum { MAX_DEVICES = 16 };

int main(void)
{
	VkApplicationInfo app = {
		.sType = VK_STRUCTURE_TYPE_APPLICATION_INFO,
		.apiVersion = VK_API_VERSION_1_3,
	};
	VkInstanceCreateInfo info = {
		.sType = VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,
		.pApplicationInfo = &app,
	};
	VkInstance instance;
	if (vkCreateInstance(&info, NULL, &instance) != VK_SUCCESS) return 1;

	VkPhysicalDevice devices[MAX_DEVICES];
	uint32_t count = MAX_DEVICES;
	VkResult result = vkEnumeratePhysicalDevices(instance, &count, devices);
	if ((result != VK_SUCCESS && result != VK_INCOMPLETE) || count == 0) return 1;

	for (uint32_t i = 0; i < count; i++) {
		VkPhysicalDeviceProperties properties;
		vkGetPhysicalDeviceProperties(devices[i], &properties);
		if (properties.deviceType != VK_PHYSICAL_DEVICE_TYPE_CPU) return 0;
	}
	return 2;
}
