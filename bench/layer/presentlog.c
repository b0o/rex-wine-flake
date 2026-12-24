// SPDX-License-Identifier: MIT
//
// presentlog: a Vulkan layer that logs Rex for Windows' frames under Wine and
// DXVK, for bench/rex_bench.py. Load it for the measured app only:
//
//   VK_ADD_LAYER_PATH=<dir of presentlog.json>
//   VK_INSTANCE_LAYERS=VK_LAYER_REXBENCH_presentlog
//   PRESENT_LOG=<file>           a line per present: its CLOCK_MONOTONIC time (ns)
//   READBACK_RECT=x,y,w,h        optional: also a hash of that region of the frame
//
// With READBACK_RECT, each present first copies the region (in swapchain
// pixels) to one of SLOTS buffers, and a logger thread writes "time hash" once
// the copy is done, so the app never waits for it (unless every slot is in
// flight). A new hash in the log is the first frame that shows a change in the
// region. The time is the present call's. Lines starting with # are comments,
// e.g. "# swapchain WxH" whenever a swapchain is created.
//
// Only the first device (DXVK's) and its newest swapchain are measured, and
// pixels are assumed to be 4 bytes.
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <vulkan/vk_layer.h>
#include <vulkan/vulkan.h>

#define EXPORT __attribute__((visibility("default")))
#define SLOTS 8
#define MAX_IMAGES 16
#define MAX_QUEUES 16

static PFN_vkGetInstanceProcAddr next_gipa;
static PFN_vkGetDeviceProcAddr next_gdpa;
static PFN_vkGetPhysicalDeviceMemoryProperties get_memory_properties;
static FILE *log_file;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;

static struct {
	VkDevice device;
	VkPhysicalDevice physical;
	PFN_vkQueuePresentKHR QueuePresentKHR;
	PFN_vkCreateSwapchainKHR CreateSwapchainKHR;
	PFN_vkGetSwapchainImagesKHR GetSwapchainImagesKHR;
	PFN_vkGetDeviceQueue GetDeviceQueue;
	PFN_vkGetDeviceQueue2 GetDeviceQueue2;
	PFN_vkCreateCommandPool CreateCommandPool;
	PFN_vkAllocateCommandBuffers AllocateCommandBuffers;
	PFN_vkBeginCommandBuffer BeginCommandBuffer;
	PFN_vkEndCommandBuffer EndCommandBuffer;
	PFN_vkResetCommandBuffer ResetCommandBuffer;
	PFN_vkCmdPipelineBarrier CmdPipelineBarrier;
	PFN_vkCmdCopyImageToBuffer CmdCopyImageToBuffer;
	PFN_vkQueueSubmit QueueSubmit;
	PFN_vkCreateSemaphore CreateSemaphore;
	PFN_vkCreateFence CreateFence;
	PFN_vkWaitForFences WaitForFences;
	PFN_vkResetFences ResetFences;
	PFN_vkCreateBuffer CreateBuffer;
	PFN_vkGetBufferMemoryRequirements GetBufferMemoryRequirements;
	PFN_vkAllocateMemory AllocateMemory;
	PFN_vkBindBufferMemory BindBufferMemory;
	PFN_vkMapMemory MapMemory;
} d;

// Readback state.
static int rect_set;
static int rx, ry;
static uint32_t rw, rh;
static VkSwapchainKHR swapchain;
static VkImage images[MAX_IMAGES];
static uint32_t image_count;
static VkExtent2D extent;
static struct {
	VkQueue queue;
	uint32_t family;
} queues[MAX_QUEUES];
static int queue_count;
static int ready; // readback resources created
static uint32_t pool_family = UINT32_MAX;
static VkCommandPool pool;
static struct {
	VkCommandBuffer cmd;
	VkBuffer buffer;
	void *data;
	VkFence fence;
	VkSemaphore done;
	int pending;
	long long time;
} slot[SLOTS];
static unsigned next_slot;
static void *logger(void *arg);

static long long now_ns(void)
{
	struct timespec ts;
	clock_gettime(CLOCK_MONOTONIC, &ts);
	return (long long)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

static void open_log(void)
{
	if (log_file) return;
	const char *path = getenv("PRESENT_LOG");
	if (path) {
		log_file = fopen(path, "a");
		if (log_file) setvbuf(log_file, NULL, _IOLBF, 0);
	}
	const char *rect = getenv("READBACK_RECT");
	if (rect && sscanf(rect, "%d,%d,%u,%u", &rx, &ry, &rw, &rh) == 4 && rx >= 0 && ry >= 0 &&
		rw && rh)
		rect_set = 1;
}

static uint64_t fnv(const uint8_t *p, size_t n)
{
	uint64_t h = 1469598103934665603ULL;
	for (size_t i = 0; i < n; i++) h = (h ^ p[i]) * 1099511628211ULL;
	return h;
}

static uint32_t queue_family(VkQueue queue)
{
	for (int i = 0; i < queue_count; i++)
		if (queues[i].queue == queue) return queues[i].family;
	return UINT32_MAX;
}

static void remember_queue(VkQueue queue, uint32_t family)
{
	if (queue_family(queue) != UINT32_MAX || queue_count == MAX_QUEUES) return;
	queues[queue_count].queue = queue;
	queues[queue_count].family = family;
	queue_count++;
}

static uint32_t memory_type(uint32_t bits)
{
	VkPhysicalDeviceMemoryProperties props;
	get_memory_properties(d.physical, &props);
	VkMemoryPropertyFlags want = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
		VK_MEMORY_PROPERTY_HOST_COHERENT_BIT | VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
	for (int pass = 0; pass < 2; pass++) {
		for (uint32_t i = 0; i < props.memoryTypeCount; i++)
			if ((bits & (1u << i)) &&
				(props.memoryTypes[i].propertyFlags & want) == want)
				return i;
		want &= ~VK_MEMORY_PROPERTY_HOST_CACHED_BIT;
	}
	return UINT32_MAX;
}

// Dispatchable objects a layer creates need the loader's dispatch pointer.
static void set_dispatch(void *object)
{
	*(void **)object = *(void **)d.device;
}

static int create_resources(uint32_t family)
{
	VkCommandPoolCreateInfo pci = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL,
		VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, family};
	if (d.CreateCommandPool(d.device, &pci, NULL, &pool) != VK_SUCCESS) return 0;
	pool_family = family;
	VkDeviceSize size = (VkDeviceSize)rw * rh * 4;
	for (int i = 0; i < SLOTS; i++) {
		VkCommandBufferAllocateInfo ai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
			NULL, pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
		if (d.AllocateCommandBuffers(d.device, &ai, &slot[i].cmd) != VK_SUCCESS) return 0;
		set_dispatch(slot[i].cmd);
		VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, NULL, 0, size,
			VK_BUFFER_USAGE_TRANSFER_DST_BIT, VK_SHARING_MODE_EXCLUSIVE, 0, NULL};
		if (d.CreateBuffer(d.device, &bi, NULL, &slot[i].buffer) != VK_SUCCESS) return 0;
		VkMemoryRequirements req;
		d.GetBufferMemoryRequirements(d.device, slot[i].buffer, &req);
		uint32_t type = memory_type(req.memoryTypeBits);
		if (type == UINT32_MAX) return 0;
		VkMemoryAllocateInfo mi = {
			VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, req.size, type};
		VkDeviceMemory memory;
		if (d.AllocateMemory(d.device, &mi, NULL, &memory) != VK_SUCCESS) return 0;
		d.BindBufferMemory(d.device, slot[i].buffer, memory, 0);
		d.MapMemory(d.device, memory, 0, VK_WHOLE_SIZE, 0, &slot[i].data);
		VkFenceCreateInfo fi = {VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, NULL, 0};
		d.CreateFence(d.device, &fi, NULL, &slot[i].fence);
		VkSemaphoreCreateInfo si = {VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO, NULL, 0};
		d.CreateSemaphore(d.device, &si, NULL, &slot[i].done);
	}
	pthread_t thread;
	if (pthread_create(&thread, NULL, logger, NULL)) return 0;
	pthread_detach(thread);
	return 1;
}

static void barrier(VkCommandBuffer cmd, VkImage image, VkImageLayout from, VkImageLayout to,
	VkAccessFlags src, VkAccessFlags dst)
{
	VkImageMemoryBarrier b = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, NULL, src, dst, from, to,
		VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED, image,
		{VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
	d.CmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
		VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, NULL, 0, NULL, 1, &b);
}

// A logger thread waits for the copies in submission order and logs each hash
// as soon as its copy has finished, so the log is current even when the app
// stops presenting. The present thread only blocks if all slots are in flight.
static pthread_cond_t changed = PTHREAD_COND_INITIALIZER;
static unsigned logged_slot; // the oldest slot the logger hasn't logged

static void *logger(void *arg)
{
	(void)arg;
	pthread_mutex_lock(&lock);
	for (;;) {
		int i = logged_slot % SLOTS;
		while (!slot[i].pending) pthread_cond_wait(&changed, &lock);
		pthread_mutex_unlock(&lock);
		d.WaitForFences(d.device, 1, &slot[i].fence, VK_TRUE, UINT64_MAX);
		d.ResetFences(d.device, 1, &slot[i].fence);
		uint64_t h = fnv(slot[i].data, (size_t)rw * rh * 4);
		if (log_file)
			fprintf(log_file, "%lld %016llx\n", slot[i].time, (unsigned long long)h);
		pthread_mutex_lock(&lock);
		slot[i].pending = 0;
		logged_slot++;
		pthread_cond_broadcast(&changed);
	}
	return NULL;
}

// With the lock held: wait until slot i has been logged.
static void finish(int i)
{
	while (slot[i].pending) pthread_cond_wait(&changed, &lock);
}

static VKAPI_ATTR VkResult VKAPI_CALL layer_QueuePresentKHR(
	VkQueue queue, const VkPresentInfoKHR *info)
{
	long long t = now_ns();
	pthread_mutex_lock(&lock);
	int readback = rect_set && info->swapchainCount == 1 && info->pSwapchains[0] == swapchain &&
		info->pImageIndices[0] < image_count && (uint32_t)rx + rw <= extent.width &&
		(uint32_t)ry + rh <= extent.height;
	uint32_t family = queue_family(queue);
	if (readback && !ready && family != UINT32_MAX) ready = create_resources(family) ? 1 : -1;
	if (readback && ready == 1 && family == pool_family) {
		int i = next_slot++ % SLOTS;
		finish(i);
		VkCommandBuffer cmd = slot[i].cmd;
		d.ResetCommandBuffer(cmd, 0);
		VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, NULL,
			VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT, NULL};
		d.BeginCommandBuffer(cmd, &bi);
		VkImage image = images[info->pImageIndices[0]];
		barrier(cmd, image, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
			VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_ACCESS_MEMORY_WRITE_BIT,
			VK_ACCESS_TRANSFER_READ_BIT);
		VkBufferImageCopy region = {
			0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {rx, ry, 0}, {rw, rh, 1}};
		d.CmdCopyImageToBuffer(cmd, image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
			slot[i].buffer, 1, &region);
		barrier(cmd, image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,
			VK_IMAGE_LAYOUT_PRESENT_SRC_KHR, VK_ACCESS_TRANSFER_READ_BIT, 0);
		d.EndCommandBuffer(cmd);
		VkPipelineStageFlags stages[8];
		uint32_t waits = info->waitSemaphoreCount < 8 ? info->waitSemaphoreCount : 8;
		for (uint32_t k = 0; k < waits; k++) stages[k] = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
		VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, waits,
			info->pWaitSemaphores, stages, 1, &cmd, 1, &slot[i].done};
		if (d.QueueSubmit(queue, 1, &si, slot[i].fence) == VK_SUCCESS) {
			slot[i].pending = 1;
			slot[i].time = t;
			pthread_cond_broadcast(&changed);
			VkPresentInfoKHR copy = *info;
			copy.waitSemaphoreCount = 1;
			copy.pWaitSemaphores = &slot[i].done;
			pthread_mutex_unlock(&lock);
			return d.QueuePresentKHR(queue, &copy);
		}
		next_slot--; // the logger expects slots in order
	}
	if (log_file && !(rect_set && ready == 1)) fprintf(log_file, "%lld\n", t);
	pthread_mutex_unlock(&lock);
	return d.QueuePresentKHR(queue, info);
}

static VKAPI_ATTR VkResult VKAPI_CALL layer_CreateSwapchainKHR(VkDevice device,
	const VkSwapchainCreateInfoKHR *info, const VkAllocationCallbacks *alloc,
	VkSwapchainKHR *out)
{
	VkSwapchainCreateInfoKHR copy = *info;
	copy.imageUsage |= VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
	VkResult result = d.CreateSwapchainKHR(device, &copy, alloc, out);
	if (result != VK_SUCCESS) result = d.CreateSwapchainKHR(device, info, alloc, out);
	if (result == VK_SUCCESS && (copy.imageUsage & VK_IMAGE_USAGE_TRANSFER_SRC_BIT)) {
		pthread_mutex_lock(&lock);
		// Finish copies from the old swapchain's images first.
		for (int i = 0; i < SLOTS && ready == 1; i++) finish(i);
		swapchain = *out;
		extent = info->imageExtent;
		image_count = MAX_IMAGES;
		if (d.GetSwapchainImagesKHR(device, *out, &image_count, images) < 0)
			image_count = 0;
		if (log_file) {
			fprintf(log_file, "# swapchain %ux%u\n", extent.width, extent.height);
			if (rect_set &&
				((uint32_t)rx + rw > extent.width ||
					(uint32_t)ry + rh > extent.height))
				fprintf(log_file,
					"# readback rect outside the swapchain: no hashes\n");
		}
		pthread_mutex_unlock(&lock);
	}
	return result;
}

static VKAPI_ATTR void VKAPI_CALL layer_GetDeviceQueue(
	VkDevice device, uint32_t family, uint32_t index, VkQueue *queue)
{
	d.GetDeviceQueue(device, family, index, queue);
	pthread_mutex_lock(&lock);
	remember_queue(*queue, family);
	pthread_mutex_unlock(&lock);
}

static VKAPI_ATTR void VKAPI_CALL layer_GetDeviceQueue2(
	VkDevice device, const VkDeviceQueueInfo2 *info, VkQueue *queue)
{
	d.GetDeviceQueue2(device, info, queue);
	pthread_mutex_lock(&lock);
	remember_queue(*queue, info->queueFamilyIndex);
	pthread_mutex_unlock(&lock);
}

static VKAPI_ATTR VkResult VKAPI_CALL layer_CreateInstance(
	const VkInstanceCreateInfo *info, const VkAllocationCallbacks *alloc, VkInstance *instance)
{
	VkLayerInstanceCreateInfo *chain = (VkLayerInstanceCreateInfo *)info->pNext;
	while (chain &&
		!(chain->sType == VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO &&
			chain->function == VK_LAYER_LINK_INFO))
		chain = (VkLayerInstanceCreateInfo *)chain->pNext;
	if (!chain) return VK_ERROR_INITIALIZATION_FAILED;
	next_gipa = chain->u.pLayerInfo->pfnNextGetInstanceProcAddr;
	chain->u.pLayerInfo = chain->u.pLayerInfo->pNext;
	PFN_vkCreateInstance create =
		(PFN_vkCreateInstance)next_gipa(VK_NULL_HANDLE, "vkCreateInstance");
	VkResult result = create(info, alloc, instance);
	if (result == VK_SUCCESS) {
		get_memory_properties = (PFN_vkGetPhysicalDeviceMemoryProperties)next_gipa(
			*instance, "vkGetPhysicalDeviceMemoryProperties");
		pthread_mutex_lock(&lock);
		open_log();
		pthread_mutex_unlock(&lock);
	}
	return result;
}

#define LOAD(name) d.name = (PFN_vk##name)next_gdpa(*device, "vk" #name)

static VKAPI_ATTR VkResult VKAPI_CALL layer_CreateDevice(VkPhysicalDevice physical,
	const VkDeviceCreateInfo *info, const VkAllocationCallbacks *alloc, VkDevice *device)
{
	VkLayerDeviceCreateInfo *chain = (VkLayerDeviceCreateInfo *)info->pNext;
	while (chain &&
		!(chain->sType == VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO &&
			chain->function == VK_LAYER_LINK_INFO))
		chain = (VkLayerDeviceCreateInfo *)chain->pNext;
	if (!chain) return VK_ERROR_INITIALIZATION_FAILED;
	PFN_vkGetInstanceProcAddr gipa = chain->u.pLayerInfo->pfnNextGetInstanceProcAddr;
	PFN_vkGetDeviceProcAddr gdpa = chain->u.pLayerInfo->pfnNextGetDeviceProcAddr;
	chain->u.pLayerInfo = chain->u.pLayerInfo->pNext;
	PFN_vkCreateDevice create = (PFN_vkCreateDevice)gipa(VK_NULL_HANDLE, "vkCreateDevice");
	VkResult result = create(physical, info, alloc, device);
	// Only the first device (DXVK's) is measured.
	if (result == VK_SUCCESS && !d.device) {
		next_gdpa = gdpa;
		d.device = *device;
		d.physical = physical;
		LOAD(QueuePresentKHR);
		LOAD(CreateSwapchainKHR);
		LOAD(GetSwapchainImagesKHR);
		LOAD(GetDeviceQueue);
		LOAD(GetDeviceQueue2);
		LOAD(CreateCommandPool);
		LOAD(AllocateCommandBuffers);
		LOAD(BeginCommandBuffer);
		LOAD(EndCommandBuffer);
		LOAD(ResetCommandBuffer);
		LOAD(CmdPipelineBarrier);
		LOAD(CmdCopyImageToBuffer);
		LOAD(QueueSubmit);
		LOAD(CreateSemaphore);
		LOAD(CreateFence);
		LOAD(WaitForFences);
		LOAD(ResetFences);
		LOAD(CreateBuffer);
		LOAD(GetBufferMemoryRequirements);
		LOAD(AllocateMemory);
		LOAD(BindBufferMemory);
		LOAD(MapMemory);
	} else if (result == VK_SUCCESS && !next_gdpa) {
		next_gdpa = gdpa;
	}
	return result;
}

EXPORT VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL presentlog_GetDeviceProcAddr(
	VkDevice device, const char *name)
{
	if (device == d.device) {
		if (!strcmp(name, "vkQueuePresentKHR"))
			return (PFN_vkVoidFunction)layer_QueuePresentKHR;
		if (!strcmp(name, "vkCreateSwapchainKHR"))
			return (PFN_vkVoidFunction)layer_CreateSwapchainKHR;
		if (!strcmp(name, "vkGetDeviceQueue"))
			return (PFN_vkVoidFunction)layer_GetDeviceQueue;
		if (!strcmp(name, "vkGetDeviceQueue2"))
			return (PFN_vkVoidFunction)layer_GetDeviceQueue2;
	}
	if (!strcmp(name, "vkGetDeviceProcAddr"))
		return (PFN_vkVoidFunction)presentlog_GetDeviceProcAddr;
	return next_gdpa(device, name);
}

EXPORT VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL presentlog_GetInstanceProcAddr(
	VkInstance instance, const char *name)
{
	if (!strcmp(name, "vkCreateInstance")) return (PFN_vkVoidFunction)layer_CreateInstance;
	if (!strcmp(name, "vkCreateDevice")) return (PFN_vkVoidFunction)layer_CreateDevice;
	if (!strcmp(name, "vkGetInstanceProcAddr"))
		return (PFN_vkVoidFunction)presentlog_GetInstanceProcAddr;
	if (!strcmp(name, "vkGetDeviceProcAddr"))
		return (PFN_vkVoidFunction)presentlog_GetDeviceProcAddr;
	return next_gipa(instance, name);
}
