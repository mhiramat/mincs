"""Slide data loader for all 12 chapters of the MINCS lecture deck."""

from . import (
    ch01_philosophy,
    ch02_architecture,
    ch03_namespaces,
    ch04_rootless,
    ch05_cgroups,
    ch06_oci_marten,
    ch07_polecat,
    ch08_cross_arch,
    ch09_ermine_vm,
    ch10_criu,
    ch11_rootless_vm_cr,
    ch12_summary,
)


def load_all_slides() -> list:
    modules = [
        ch01_philosophy,
        ch02_architecture,
        ch03_namespaces,
        ch04_rootless,
        ch05_cgroups,
        ch06_oci_marten,
        ch07_polecat,
        ch08_cross_arch,
        ch09_ermine_vm,
        ch10_criu,
        ch11_rootless_vm_cr,
        ch12_summary,
    ]
    slides = []
    for mod in modules:
        slides.extend(mod.SLIDES)
    return slides
