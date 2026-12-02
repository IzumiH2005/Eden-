// Module header for a Horizon NSO: word 0 unused, word 1 = offset of MOD0.
// rtld writes its module object into the area MOD0 names (last field), so it lives in .bss.
    .section .text.crt0, "ax"
    .global __module_start
    .hidden __module_start
__module_start:
    .word 0
    .word __mod0 - __module_start

    .section .rodata.mod0, "a"
    .balign 4
__mod0:
    .ascii "MOD0"
    .word _DYNAMIC - __mod0
    .word __bss_start__ - __mod0
    .word __bss_end__ - __mod0
    .word 0
    .word 0
    .word __module_object - __mod0

    .section .bss.modobj, "aw", %nobits
    .balign 8
__module_object:
    .space 0x100
