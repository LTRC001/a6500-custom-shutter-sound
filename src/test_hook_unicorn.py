#!/usr/bin/env python3
"""Emulate the generated EventManager::push hook with Unicorn.

Tests for v3 (beepPlay public id 0x35, no audio embedded in the hook):
1. cold hook call (cache empty): helper reads /proc/self/maps, finds fake libObj,
   original push is called, beepPlay is called for a capture-frame event.
2. unrelated event: original push called, no beep.
3. S2 shutter-full press is ignored (it happens before AF/exposure completes).
4. every capture-frame event beeps, including three burst frames.
5. the DSO contains no avsystemsound paths or sound blobs.
"""
import json
import struct
from pathlib import Path

from unicorn import (
    Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UC_PROT_ALL,
)
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
    UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R12,
    UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
)
from elftools.elf.elffile import ELFFile

DSO_PATH = Path(__file__).resolve().parent / "liba6500sound_hook.so"
META = json.loads((DSO_PATH.parent / "liba6500sound_hook.meta.json").read_text())
BASE = 0x10000000
HOOK_VA = int(META["hook_va"], 16)
CACHE_VA = 0x10468
FAKE_LIBOBJ = 0x05000000
PUSH_OFF = 0x831861
BEEP_OFF = 0x3750e9
EVENT_CAPTURE_START = 0x3100850b
EVENT_SHUTTER_FULL = 0x15010032
STACK = 0x30000000
STACK_SIZE = 0x100000
SENTINEL = 0x20000F00
MAPS_BUF = 0x60000000
MAPS_SIZE = 0x200000


def p32(x):
    return struct.pack("<I", x & 0xFFFFFFFF)


def r32(mu, addr):
    return struct.unpack("<I", bytes(mu.mem_read(addr, 4)))[0]


def w32(mu, addr, value):
    mu.mem_write(addr, p32(value))


def cstr(mu, addr, limit=4096):
    out = bytearray()
    for i in range(limit):
        b = bytes(mu.mem_read(addr + i, 1))[0]
        if not b:
            return out.decode("latin1")
        out.append(b)
    raise RuntimeError("unterminated string")


class HookEmu:
    def __init__(self, maps_text, initial_cache=0, event_id=EVENT_CAPTURE_START):
        self.mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.syscalls = []
        self.opens = []
        self.push_calls = []
        self.beep_calls = []
        self.event_id = event_id
        self.maps_text = maps_text.encode()
        self.maps_done = False
        self.mu.mem_map(0, 0x1000, UC_PROT_ALL)
        self.mu.mem_map(BASE, 0x80000, UC_PROT_ALL)
        self.mu.mem_map(STACK, STACK_SIZE, UC_PROT_ALL)
        self.mu.mem_map(0x20000000, 0x1000, UC_PROT_ALL)
        self.mu.mem_map(MAPS_BUF, MAPS_SIZE, UC_PROT_ALL)
        # The diagnostic build also touches libObj's capture-event vtable in
        # its RW data segment (offset ~0x10d9a8c), so map the full span.
        self.mu.mem_map(FAKE_LIBOBJ, 0x1100000, UC_PROT_ALL)
        self.mu.mem_map(0x40000000, 0x1000, UC_PROT_ALL)
        # load PT_LOAD segments at BASE
        with DSO_PATH.open("rb") as f:
            elf = ELFFile(f)
            raw = DSO_PATH.read_bytes()
            for seg in elf.iter_segments():
                if seg["p_type"] != "PT_LOAD":
                    continue
                va = seg["p_vaddr"]
                off = seg["p_offset"]
                size = seg["p_filesz"]
                if va + size > 0x80000:
                    raise RuntimeError(f"segment out of emu region {va:#x}+{size:#x}")
                self.mu.mem_write(BASE + va, raw[off:off + size])
        w32(self.mu, BASE + CACHE_VA, initial_cache)
        # fake libObj and stubs
        self.mu.mem_write(FAKE_LIBOBJ + 0x831860, b"\x1e\xff\x2f\xe1")  # bx lr (not executed)
        self.mu.mem_write(FAKE_LIBOBJ + 0x3750e8, b"\x1e\xff\x2f\xe1")
        # hook intercept points
        self.mu.hook_add(UC_HOOK_CODE, self.on_push, begin=FAKE_LIBOBJ + 0x831860,
                         end=FAKE_LIBOBJ + 0x831860)
        self.mu.hook_add(UC_HOOK_CODE, self.on_beep, begin=FAKE_LIBOBJ + 0x3750e8,
                         end=FAKE_LIBOBJ + 0x3750e8)
        self.mu.hook_add(UC_HOOK_INTR, self.on_intr)
        # event object: this=0x40000010? event ptr=0x40000020
        w32(self.mu, 0x40000020 + 4, event_id)
        # registers
        sp = STACK + STACK_SIZE - 0x100
        self.mu.reg_write(UC_ARM_REG_SP, sp)
        self.mu.reg_write(UC_ARM_REG_LR, SENTINEL)
        self.mu.reg_write(UC_ARM_REG_R0, 0x40000010)
        self.mu.reg_write(UC_ARM_REG_R1, 0x40000020)
        self.mu.reg_write(UC_ARM_REG_R2, 1)
        self.sp0 = sp

    def on_push(self, mu, address, size, _):
        self.push_calls.append((mu.reg_read(UC_ARM_REG_R0),
                                mu.reg_read(UC_ARM_REG_R1),
                                mu.reg_read(UC_ARM_REG_R2)))
        mu.reg_write(UC_ARM_REG_R0, 0xA5A5A5A5)
        lr = mu.reg_read(UC_ARM_REG_LR)
        cpsr = mu.reg_read(UC_ARM_REG_CPSR)
        mu.reg_write(UC_ARM_REG_CPSR, cpsr & ~0x20)
        mu.reg_write(UC_ARM_REG_PC, lr)

    def on_beep(self, mu, address, size, _):
        self.beep_calls.append((mu.reg_read(UC_ARM_REG_R0),
                                mu.reg_read(UC_ARM_REG_R1)))
        mu.reg_write(UC_ARM_REG_R0, 0)
        lr = mu.reg_read(UC_ARM_REG_LR)
        cpsr = mu.reg_read(UC_ARM_REG_CPSR)
        mu.reg_write(UC_ARM_REG_CPSR, cpsr & ~0x20)
        mu.reg_write(UC_ARM_REG_PC, lr)

    def on_intr(self, mu, intno, _):
        if intno != 2:
            raise RuntimeError(f"interrupt {intno}")
        nr = mu.reg_read(UC_ARM_REG_R7)
        a0 = mu.reg_read(UC_ARM_REG_R0)
        a1 = mu.reg_read(UC_ARM_REG_R1)
        a2 = mu.reg_read(UC_ARM_REG_R2)
        a3 = mu.reg_read(UC_ARM_REG_R3)
        a4 = mu.reg_read(UC_ARM_REG_R4)
        self.syscalls.append((nr, a0, a1, a2, a3, a4))
        if nr == 0xC0:  # mmap2
            mu.reg_write(UC_ARM_REG_R0, MAPS_BUF)
        elif nr == 5:  # open
            path = cstr(mu, a0)
            self.opens.append(path)
            if path != "/proc/self/maps":
                mu.reg_write(UC_ARM_REG_R0, 0xFFFFFFFF)
            else:
                mu.reg_write(UC_ARM_REG_R0, 3)
        elif nr == 3:  # read
            if a0 == 3 and not self.maps_done:
                mu.mem_write(a1, self.maps_text)
                mu.reg_write(UC_ARM_REG_R0, len(self.maps_text))
                self.maps_done = True
            else:
                mu.reg_write(UC_ARM_REG_R0, 0)
        elif nr == 6:
            mu.reg_write(UC_ARM_REG_R0, 0)
        elif nr == 91:  # munmap
            mu.reg_write(UC_ARM_REG_R0, 0)
        else:
            raise RuntimeError(f"unexpected syscall {nr}")

    def run(self):
        self.mu.emu_start(BASE + HOOK_VA, SENTINEL, timeout=5_000_000, count=100000)
        return self.mu

    def result(self):
        return {
            "r0": self.mu.reg_read(UC_ARM_REG_R0),
            "sp_ok": self.mu.reg_read(UC_ARM_REG_SP) == self.sp0,
            "cache": r32(self.mu, BASE + CACHE_VA),
            "opens": self.opens,
            "push_calls": self.push_calls,
            "beep_calls": self.beep_calls,
            "syscalls": linear(self.syscalls),
        }


def linear(syscalls):
    # summarize only; don't print huge args
    return [(nr, hex(a0), hex(a1)) for nr, a0, a1, *_ in syscalls]


def main():
    raw = DSO_PATH.read_bytes()
    assert META["audio_embedded"] is False
    assert META["beep_public_id"] == "0x35"
    assert META["event_capture_start"] == "0x3100850b"
    for needle in (b"avsystemsound", b"Dslr_Emnt", b"/tmp/ssnd_", b"custom_shutter"):
        assert needle not in raw, f"unexpected embedded audio marker {needle!r}"
    assert b"/tmp/ssnd.log" in raw and b"/proc/self/maps" in raw
    maps = (
        "00400000-00480000 r-xp 00000000 1f:04 1 /bin/sh\n"
        "05000000-05500000 r-xp 00000000 1f:04 2 /usr/lib/libObj.so\n"
        "05500000-05530000 rw-p 00000000 1f:04 2 /usr/lib/libObj.so\n"
    )
    e1 = HookEmu(maps, initial_cache=0, event_id=EVENT_CAPTURE_START)
    e1.run()
    print("test1", e1.result())
    assert e1.mu.reg_read(UC_ARM_REG_R0) == 0xA5A5A5A5
    assert e1.push_calls and len(e1.beep_calls) == 1
    assert e1.beep_calls[0][1] == 0x35
    assert r32(e1.mu, BASE + CACHE_VA) == FAKE_LIBOBJ
    assert e1.opens == ["/proc/self/maps"]
    e2 = HookEmu(maps, initial_cache=FAKE_LIBOBJ, event_id=0x12345678)
    e2.run()
    print("test2", e2.result())
    assert e2.mu.reg_read(UC_ARM_REG_R0) == 0xA5A5A5A5
    assert e2.push_calls and not e2.beep_calls
    assert e2.opens == []
    e3 = HookEmu(maps, initial_cache=FAKE_LIBOBJ, event_id=EVENT_SHUTTER_FULL)
    e3.run()
    print("test3", e3.result())
    assert e3.mu.reg_read(UC_ARM_REG_R0) == 0xA5A5A5A5
    assert e3.push_calls and not e3.beep_calls
    assert e3.opens == []
    for i in range(3):
        e4 = HookEmu(maps, initial_cache=FAKE_LIBOBJ, event_id=EVENT_CAPTURE_START)
        e4.run()
        print(f"test4.{i+1}", e4.result())
        assert e4.mu.reg_read(UC_ARM_REG_R0) == 0xA5A5A5A5
        assert e4.push_calls and len(e4.beep_calls) == 1
        assert e4.beep_calls[0][1] == 0x35
        assert e4.opens == []
    print("OK")


if __name__ == "__main__":
    main()
