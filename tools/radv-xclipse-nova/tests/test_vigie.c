/* Builds the seven Vigie compute shaders and validates them with nir_validate_shader, then runs the
 * generic NIR clean-up passes and validates again.
 *
 * How it was run (EdEn.claude, v9, again for v11):
 *  1. A host debug build of the patched tree:
 *       meson setup build-host --buildtype=debug -Db_ndebug=false -Dvulkan-drivers=amd -Dgallium-drivers= \
 *         -Dplatforms= -Dllvm=disabled -Dvideo-codecs= -Dglx=disabled -Degl=disabled -Dgbm=disabled \
 *         -Dgles1=disabled -Dgles2=disabled -Dzstd=disabled -Dtools= -Dvulkan-layers= -Dlmsensors=disabled \
 *         -Dperfetto=false -Dallow-fallback-for=libdrm --force-fallback-for=expat,libdrm,zlib \
 *         -Dlibdrm:default_library=static -Dexpat:default_library=static
 *       ninja -C build-host src/amd/vulkan/libvulkan_radeon.so
 *  2. This file compiled with the flags of meta/radv_meta_xclipse_vigie.c from build-host/compile_commands.json,
 *     linked with build-host/.../nir_radv_meta_nir.c.o, libamd_common.a, libnir.a, libcompiler.a and the
 *     libraries of src/util (in a --start-group), plus stubs (abort()) for the radv / vk_meta functions that only
 *     the recording path uses (test_vigie_stubs.c).
 *  3. NIR_DEBUG=validate ./test_vigie : every stage must print "valid". */
#include "meta/radv_meta_xclipse_vigie.c"
#include "compiler/glsl_types.h"
#include <stdio.h>

int
main(void)
{
   glsl_type_singleton_init_or_ref();
   nir_shader *(*build[])(void) = {build_s1, build_s1b, build_s2, build_s3, build_s4, build_s5, build_s6};
   const char *names[] = {"S1", "S1b", "S2", "S3", "S4", "S5", "S6"};
   for (unsigned i = 0; i < 7; i++) {
      nir_shader *s = build[i]();
      nir_validate_shader(s, "after build");
      nir_lower_vars_to_ssa(s);
      nir_validate_shader(s, "after vars_to_ssa");
      bool progress;
      do {
         progress = false;
         progress |= nir_opt_copy_prop(s);
         progress |= nir_opt_dce(s);
         progress |= nir_opt_cse(s);
         progress |= nir_opt_dead_cf(s);
      } while (progress);
      nir_validate_shader(s, "after clean-up");
      unsigned n = 0;
      nir_foreach_function_impl (impl, s)
         nir_foreach_block (blk, impl)
            nir_foreach_instr (instr, blk)
               n++;
      printf("%-4s valid, %u NIR instructions, workgroup %ux%u, shared %u bytes\n", names[i], n,
             s->info.workgroup_size[0], s->info.workgroup_size[1], s->info.shared_size);
      if (i == 2) {
         FILE *f = fopen("s2.nir", "w");
         nir_print_shader(s, f);
         fclose(f);
      }
      ralloc_free(s);
   }
   glsl_type_singleton_decref();
   return 0;
}
