/* ACO harness: records the barrier that hands a 2340x1080 image to presentation, several times, on the
 * host build with the null winsys, so the Vigie shaders go through ACO and the recording path runs. */
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define VK_NO_PROTOTYPES
#include <vulkan/vulkan.h>

#define CK(x)                                                                                                    \
   do {                                                                                                          \
      VkResult r_ = (x);                                                                                         \
      if (r_) {                                                                                                  \
         fprintf(stderr, "%s: %d\n", #x, r_);                                                                    \
         exit(1);                                                                                                \
      }                                                                                                          \
   } while (0)

int
main(int argc, char **argv)
{
   void *so = dlopen(argv[1], RTLD_NOW);
   if (!so) {
      fprintf(stderr, "%s\n", dlerror());
      return 1;
   }
   PFN_vkGetInstanceProcAddr gipa = (PFN_vkGetInstanceProcAddr)dlsym(so, "vk_icdGetInstanceProcAddr");
#define I(n) PFN_##n n = (PFN_##n)gipa(inst, #n)
   VkInstance inst = NULL;
   I(vkCreateInstance);
   VkApplicationInfo ai = {VK_STRUCTURE_TYPE_APPLICATION_INFO, .apiVersion = VK_API_VERSION_1_3};
   CK(vkCreateInstance(&(VkInstanceCreateInfo){VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, .pApplicationInfo = &ai},
                       NULL, &inst));
   I(vkEnumeratePhysicalDevices);
   I(vkCreateDevice);
   I(vkGetDeviceProcAddr);
   uint32_t n = 1;
   VkPhysicalDevice pd;
   CK(vkEnumeratePhysicalDevices(inst, &n, &pd));
   printf("physical devices: %u\n", n);
   if (!n) return 1;
   float prio = 1;
   VkDeviceQueueCreateInfo qi = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, .queueFamilyIndex = 0,
                                 .queueCount = 1, .pQueuePriorities = &prio};
   VkPhysicalDeviceVulkan13Features f13 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES,
                                           .synchronization2 = 1};
   VkDevice dev;
   CK(vkCreateDevice(pd, &(VkDeviceCreateInfo){VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, .pNext = &f13,
                                               .queueCreateInfoCount = 1, .pQueueCreateInfos = &qi},
                     NULL, &dev));
#define D(n) PFN_##n n = (PFN_##n)vkGetDeviceProcAddr(dev, #n)
   D(vkCreateImage);
   D(vkGetImageMemoryRequirements);
   D(vkAllocateMemory);
   D(vkBindImageMemory);
   D(vkCreateCommandPool);
   D(vkAllocateCommandBuffers);
   D(vkBeginCommandBuffer);
   D(vkEndCommandBuffer);
   D(vkCmdPipelineBarrier2);

   VkImage img;
   CK(vkCreateImage(dev,
                    &(VkImageCreateInfo){VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, .imageType = VK_IMAGE_TYPE_2D,
                                         .format = VK_FORMAT_R8G8B8A8_UNORM, .extent = {2340, 1080, 1},
                                         .mipLevels = 1, .arrayLayers = 1, .samples = 1,
                                         .tiling = VK_IMAGE_TILING_OPTIMAL,
                                         .usage = VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT |
                                                  VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_SAMPLED_BIT},
                    NULL, &img));
   VkMemoryRequirements mr;
   vkGetImageMemoryRequirements(dev, img, &mr);
   VkDeviceMemory mem;
   CK(vkAllocateMemory(dev, &(VkMemoryAllocateInfo){VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, .allocationSize = mr.size,
                                                     .memoryTypeIndex = __builtin_ctz(mr.memoryTypeBits)},
                       NULL, &mem));
   CK(vkBindImageMemory(dev, img, mem, 0));
   VkCommandPool pool;
   CK(vkCreateCommandPool(dev, &(VkCommandPoolCreateInfo){VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO}, NULL, &pool));

   const int frames = argc > 2 ? atoi(argv[2]) : 1;
   for (int f = 0; f < frames; f++) {
      VkCommandBuffer cb;
      CK(vkAllocateCommandBuffers(dev,
                                  &(VkCommandBufferAllocateInfo){VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
                                                                 .commandPool = pool, .commandBufferCount = 1},
                                  &cb));
      CK(vkBeginCommandBuffer(cb, &(VkCommandBufferBeginInfo){VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}));
      VkImageMemoryBarrier2 b = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2,
                                 .srcStageMask = VK_PIPELINE_STAGE_2_COLOR_ATTACHMENT_OUTPUT_BIT,
                                 .srcAccessMask = VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT,
                                 .dstStageMask = VK_PIPELINE_STAGE_2_BOTTOM_OF_PIPE_BIT,
                                 .oldLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL,
                                 .newLayout = VK_IMAGE_LAYOUT_PRESENT_SRC_KHR,
                                 .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                 .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
                                 .image = img,
                                 .subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
      vkCmdPipelineBarrier2(cb, &(VkDependencyInfo){VK_STRUCTURE_TYPE_DEPENDENCY_INFO, .imageMemoryBarrierCount = 1,
                                                    .pImageMemoryBarriers = &b});
      CK(vkEndCommandBuffer(cb));
      printf("frame %d recorded\n", f);
   }
   printf("ok\n");
   return 0;
}
