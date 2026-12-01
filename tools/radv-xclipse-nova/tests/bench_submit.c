/* Submit-path benchmark: N x (vkQueueSubmit of one empty command buffer + fence wait), with
 * optional busy worker threads to stand in for the emulator's JIT/CPU threads. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <vulkan/vulkan.h>
#define CK(x) do { VkResult r_ = (x); if (r_) { fprintf(stderr, "%s -> %d\n", #x, r_); exit(1); } } while (0)
static atomic_int stop;
static atomic_ulong work[16];
static void *spin(void *p) {
   int i = (int)(long)p; unsigned long n = 0; volatile double x = 1;
   while (!atomic_load_explicit(&stop, memory_order_relaxed)) { for (int k = 0; k < 1000; k++) x = x * 1.0000001 + 1e-9; n++; }
   atomic_store(&work[i], n); return NULL;
}
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }
int main(int argc, char **argv) {
   int iters = atoi(argv[2]), nthr = argc > 3 ? atoi(argv[3]) : 0;
   void *so = dlopen(argv[1], RTLD_NOW); if (!so) { fprintf(stderr, "%s\n", dlerror()); return 1; }
   PFN_vkGetInstanceProcAddr gipa = (PFN_vkGetInstanceProcAddr)dlsym(so, "vk_icdGetInstanceProcAddr");
#define I(n) PFN_##n n = (PFN_##n)gipa(inst, #n)
   VkInstance inst = NULL; I(vkCreateInstance);
   VkApplicationInfo ai = {VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_3};
   CK(vkCreateInstance(&(VkInstanceCreateInfo){VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &ai}, NULL, &inst));
   I(vkEnumeratePhysicalDevices); I(vkCreateDevice); I(vkGetDeviceProcAddr);
   uint32_t n = 1; VkPhysicalDevice pd; CK(vkEnumeratePhysicalDevices(inst, &n, &pd));
   float prio = 1; VkDevice dev;
   VkDeviceQueueCreateInfo qi = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = 0, .queueCount = 1, .pQueuePriorities = &prio};
   CK(vkCreateDevice(pd, &(VkDeviceCreateInfo){VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .queueCreateInfoCount = 1, .pQueueCreateInfos = &qi}, NULL, &dev));
#define D(n) PFN_##n n = (PFN_##n)vkGetDeviceProcAddr(dev, #n)
   D(vkGetDeviceQueue); D(vkCreateCommandPool); D(vkAllocateCommandBuffers); D(vkBeginCommandBuffer);
   D(vkEndCommandBuffer); D(vkQueueSubmit); D(vkCreateFence); D(vkWaitForFences); D(vkResetFences);
   D(vkCmdPipelineBarrier); D(vkDestroyDevice);
   VkQueue q; vkGetDeviceQueue(dev, 0, 0, &q);
   VkCommandPool pool; CK(vkCreateCommandPool(dev, &(VkCommandPoolCreateInfo){VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, .queueFamilyIndex = 0}, NULL, &pool));
   VkCommandBuffer cb; CK(vkAllocateCommandBuffers(dev, &(VkCommandBufferAllocateInfo){VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, .commandPool = pool, .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY, .commandBufferCount = 1}, &cb));
   CK(vkBeginCommandBuffer(cb, &(VkCommandBufferBeginInfo){VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}));
   vkCmdPipelineBarrier(cb, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0,
                        1, &(VkMemoryBarrier){VK_STRUCTURE_TYPE_MEMORY_BARRIER, .srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT, .dstAccessMask = VK_ACCESS_MEMORY_READ_BIT}, 0, NULL, 0, NULL);
   CK(vkEndCommandBuffer(cb));
   VkFence f; CK(vkCreateFence(dev, &(VkFenceCreateInfo){VK_STRUCTURE_TYPE_FENCE_CREATE_INFO}, NULL, &f));
   VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, .commandBufferCount = 1, .pCommandBuffers = &cb};
   for (int i = 0; i < 50; i++) { CK(vkQueueSubmit(q, 1, &si, f)); CK(vkWaitForFences(dev, 1, &f, 1, ~0ull)); CK(vkResetFences(dev, 1, &f)); }
   pthread_t th[16]; for (int i = 0; i < nthr; i++) pthread_create(&th[i], NULL, spin, (void *)(long)i);
   double t0 = now();
   for (int i = 0; i < iters; i++) { CK(vkQueueSubmit(q, 1, &si, f)); CK(vkWaitForFences(dev, 1, &f, 1, ~0ull)); CK(vkResetFences(dev, 1, &f)); }
   double t1 = now();
   atomic_store(&stop, 1); unsigned long tot = 0;
   for (int i = 0; i < nthr; i++) { pthread_join(th[i], NULL); tot += work[i]; }
   printf("submit+wait %.2f us  worker_rate %.0f/s\n", (t1 - t0) * 1e6 / iters, nthr ? tot / (t1 - t0) : 0.0);
   vkDestroyDevice(dev, NULL);
   return 0;
}
