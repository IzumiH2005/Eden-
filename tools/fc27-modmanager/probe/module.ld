/* Three page-aligned segments in NSO order: text (RX) at 0, ro (R), data+bss (RW). */
PHDRS {
  text PT_LOAD FLAGS(5);
  ro   PT_LOAD FLAGS(4);
  data PT_LOAD FLAGS(6);
  dyn  PT_DYNAMIC FLAGS(6);
}
SECTIONS {
  . = 0;
  .text : { KEEP(*(.text.crt0)) *(.text .text.*) } :text
  .plt  : { *(.plt .plt.*) } :text
  . = ALIGN(0x1000);
  .rodata : { KEEP(*(.rodata.mod0)) *(.rodata .rodata.*) } :ro
  .dynsym   : { *(.dynsym) } :ro
  .dynstr   : { *(.dynstr) } :ro
  .hash     : { *(.hash) } :ro
  .gnu.hash : { *(.gnu.hash) } :ro
  .rela.dyn : { *(.rela.dyn) } :ro
  .rela.plt : { *(.rela.plt) } :ro
  .note.gnu.build-id : { *(.note.gnu.build-id) } :ro
  .eh_frame_hdr : { *(.eh_frame_hdr) } :ro
  .eh_frame : { KEEP(*(.eh_frame)) } :ro
  . = ALIGN(0x1000);
  .dynamic : { *(.dynamic) } :data :dyn
  .got     : { *(.got) } :data
  .got.plt : { *(.got.plt) } :data
  .data    : { *(.data .data.*) } :data
  . = ALIGN(8);
  HIDDEN(__bss_start__ = .);
  .bss : { *(.bss .bss.*) *(COMMON) } :data
  . = ALIGN(8);
  HIDDEN(__bss_end__ = .);
  /DISCARD/ : { *(.comment) *(.note.GNU-stack) *(.interp) }
}
