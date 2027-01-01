#!/usr/bin/env python3
"""Build the v3 A6500 shutter-sound hook (EventManager::push interposer).

v3 is the "replaceable sound / restore WPS" build.  It keeps the verified v1
trigger (capture-frame event 0x3100850b) and the proven APP beep channel, but:
  * does not embed any audio and does not bind-mount sound files from DT_INIT;
  * plays public beepPlay(0x35), which ModelBeep maps to internal 0x34 =
    Dslr_Emnt_WPS_Push.bin, a rarely used stock slot;
  * /setting/early_mount.sh binds only /setting/sounds/custom_shutter.bin over
    Dslr_Emnt_WPS_Push.bin, so WPS_Connect/PBC stay stock and only replacing one
    file + rebooting changes the shutter sound (no hook rebuild).
"""
import argparse
import json
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile

import build_template as bt

HERE = Path(__file__).resolve().parent
HOOK_NAME = b"_ZN12EventManager4pushEP5Eventb"
HOOK_SOUNDS = list(bt.SOUNDS) + [
    ("wps", "Dslr_Emnt_WPS_Connect.bin", "Dslr_Emnt_WPS_Connect.bin"),
]
EMBED_AUDIO = False                 # v3: hook must not embed or mount audio
CACHE_GOT = 0x10468                 # libgcc __gmon_start__ GLOB_DAT slot
CACHE_DELTA = 0x20000 - CACHE_GOT   # segment base - cache VA
PUSH_OFF = 0x831861                 # libObj.so (Thumb bit set)
BEEP_OFF = 0x3750e9                 # libObj.so (Thumb bit set)
EVENT_CAPTURE_START = 0x3100850b  # per still frame, observed after S2
VT_BEGIN_REL = 0xA00                # OBJSCALAR::SequenceSequenceRawCaptureEvt::Begin wrapper
VT_FIN_REL = 0xC00                  # ...::SeqFin wrapper
# AppWidgetBase::beepPlay takes a 1-based public beep id.  ModelBeep converts
# it with id-1 before ObjSystemSound looks it up in beeplist.txt.  Public 0x35
# therefore plays internal id 0x34 = BEEP_ID_SND_WPS_PUSH.  v1 used public
# 0x33 -> internal WPS_Connect, which made WPS prompts play the shutter sound.
BEEP_WPS_PUSH = 0x35
# Backwards-compatible alias for old comments/tests; this is v3's public id.
BEEP_WPS_CONNECT = BEEP_WPS_PUSH


def sysv_hash(name: bytes) -> int:
    h = 0
    for c in name:
        h = ((h << 4) + c) & 0xFFFFFFFF
        g = h & 0xF0000000
        h ^= g >> 24
        h &= ~g
        h &= 0xFFFFFFFF
    return h


def make_hook_asm(hook_va, maps_off, search_off, cache_delta, log_off=None,
                  vt_slots_va=None, vt_slots_page_off=None,
                  vt_begin_va=None, vt_fin_va=None):
    base_const = (hook_va + 8) & 0xFFFFFFFF
    vt_patch_code = ""
    if log_off is not None:
        if None in (vt_slots_va, vt_slots_page_off, vt_begin_va, vt_fin_va):
            raise ValueError("trace build needs vtable patch addresses")
        # The diagnostic build also swaps the two virtual slots of
        # OBJSCALAR::SequenceSequenceRawCaptureEvt (vtable VAs: libObj +
        # 0x10d9a8c is Begin, +0x10d9a9c is SeqFin; the corresponding file
        # offsets are 0x10d1a8c / 0x10d1a9c, shifted by 0x8000).  Both live
        # in libObj's RW segment.
        # Our saved handlers live in the new segment's data page, which is
        # mapped RX by the loader; make just that one page writable once.
        vt_patch_code = f"""
    ldr r0, =0x{vt_slots_va:08x}
    add r0, r10, r0
    ldr r1, [r0]
    cmp r1, #0
    bne vt_patch_done
    ldr r0, =0x{vt_slots_page_off:08x}
    add r0, r10, r0
    mov r1, #0x1000
    mov r2, #3
    mov r7, #125
    svc #0
    cmp r0, #0
    blt vt_patch_done
    ldr r1, =0x{vt_slots_va:08x}
    add r1, r10, r1
    mov r0, #3
    str r0, [r1]
    ldr r2, =0x10d9a8c
    add r2, r8, r2
    ldr r3, [r2]
    str r3, [r1, #4]
    ldr r3, =0x{vt_begin_va:08x}
    add r3, r10, r3
    str r3, [r2]
    ldr r2, =0x10d9a9c
    add r2, r8, r2
    ldr r3, [r2]
    str r3, [r1, #8]
    ldr r3, =0x{vt_fin_va:08x}
    add r3, r10, r3
    str r3, [r2]
    mov r0, #1
    str r0, [r1]
vt_patch_done:
"""
    trace_code = ""
    if log_off is not None:
        trace_code = f"""
    mov r9, r7
    sub sp, sp, #16
    mov r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    str r9, [sp, #8]
    mov r0, #1
    mov r1, sp
    movw r7, #263
    svc #0
    ldr r0, =0x{log_off:08x}
    add r0, r10, r0
    ldr r1, =0x441
    ldr r2, =0x1a4
    mov r7, #5
    svc #0
    cmp r0, #0
    blt tr_cleanup
    str r0, [sp, #12]
    mov r1, sp
    mov r2, #12
    mov r7, #4
    svc #0
    ldr r0, [sp, #12]
    mov r7, #6
    svc #0
tr_cleanup:
    mov r7, r9
    add sp, sp, #16
"""
    return f"""
.syntax unified
.arm
hook_push:
    mov r12, pc
    push {{r4, r5, r6, r7, r8, r9, r10, lr}}
    mov r4, r0
    mov r5, r1
    mov r6, r2
    ldr r0, =0x{base_const:08x}
    sub r12, r12, r0
    mov r10, r12
    ldr r7, =0x{CACHE_GOT:08x}
    add r7, r10, r7
    ldr r8, [r7]
    cmp r8, #0
    bne hook_have_base
    mov r0, r10
    bl find_libobj_base
    cmp r0, #0
    beq hook_no_base
    mov r8, r0
    str r8, [r7]
hook_have_base:
{vt_patch_code}
    ldr r7, [r5, #4]
{trace_code}
    mov r0, r4
    mov r1, r5
    mov r2, r6
    ldr r12, =0x{PUSH_OFF:08x}
    add r12, r8, r12
    blx r12
    mov r9, r0
    ldr r12, =0x{EVENT_CAPTURE_START:08x}
    cmp r7, r12
    bne hook_done
    mov r0, #0
    mov r1, #0x{BEEP_WPS_PUSH:02x}
    ldr r12, =0x{BEEP_OFF:08x}
    add r12, r8, r12
    blx r12
hook_done:
    mov r0, r9
    pop {{r4, r5, r6, r7, r8, r9, r10, pc}}
hook_no_base:
    mov r0, #0
    pop {{r4, r5, r6, r7, r8, r9, r10, pc}}

find_libobj_base:
    push {{r4, r5, r6, r7, r8, r9, r10, lr}}
    mov r10, r0
    mov r0, #0
    ldr r1, =0x100000
    mov r2, #3
    ldr r3, =0x22
    mvn r4, #0
    mov r5, #0
    mov r7, #192
    svc #0
    cmp r0, #0
    blt fm_fail
    mov r8, r0
    ldr r0, =0x{maps_off:08x}
    add r0, r10, r0
    mov r1, #0
    mov r7, #5
    svc #0
    cmp r0, #0
    blt fm_unmap
    mov r4, r0
    mov r5, #0
fm_read_loop:
    mov r0, r4
    add r1, r8, r5
    ldr r2, =0x100000
    sub r2, r2, r5
    cmp r2, #0
    ble fm_read_done
    mov r7, #3
    svc #0
    cmp r0, #0
    ble fm_read_done
    add r5, r5, r0
    b fm_read_loop
fm_read_done:
    mov r0, r4
    mov r7, #6
    svc #0
    add r5, r8, r5
    ldr r6, =0x{search_off:08x}
    add r6, r10, r6
    mov r4, r8
fm_scan_loop:
    add r0, r4, #9
    cmp r0, r5
    bgt fm_unmap
    mov r7, #0
fm_cmp_loop:
    ldrb r0, [r4, r7]
    ldrb r1, [r6, r7]
    cmp r0, r1
    bne fm_next
    add r7, r7, #1
    cmp r7, #9
    blt fm_cmp_loop
    b fm_found
fm_next:
    add r4, r4, #1
    b fm_scan_loop
fm_found:
    mov r6, r4
fm_back:
    subs r6, r6, #1
    cmp r6, r8
    blt fm_unmap
    ldrb r0, [r6]
    cmp r0, #10
    bne fm_back
    add r6, r6, #1
    mov r5, #0
    mov r7, #8
fm_parse:
    ldrb r0, [r6]
    subs r1, r0, #48
    cmp r1, #9
    bls fm_digit
    subs r1, r0, #87
    cmp r1, #15
    bhi fm_bad
    cmp r1, #10
    blo fm_bad
fm_digit:
    mov r2, #16
    mul r5, r2, r5
    add r5, r5, r1
    add r6, r6, #1
    subs r7, r7, #1
    bne fm_parse
    b fm_ok
fm_bad:
    mov r5, #0
fm_ok:
    mov r0, r8
    ldr r1, =0x100000
    mov r7, #91
    svc #0
    mov r0, r5
    pop {{r4, r5, r6, r7, r8, r9, r10, pc}}
fm_unmap:
    mov r0, r8
    ldr r1, =0x100000
    mov r7, #91
    svc #0
fm_fail:
    mov r0, #0
    pop {{r4, r5, r6, r7, r8, r9, r10, pc}}
""".replace("{cache_delta}", str(cache_delta))


def make_vt_handler_asm(label, entry_va, log_off, slot_va, marker):
    """Return an ARM tail-call wrapper that logs marker then runs original."""
    return f"""
.syntax unified
.arm
{label}:
    mov r12, pc
    push {{r0, r1, r2, r3, r4, r5, r7, lr}}
    ldr r0, =0x{entry_va + 8:08x}
    sub r5, r12, r0
    ldr r4, =0x{marker:08x}
    sub sp, sp, #16
    mov r0, #0
    str r0, [sp]
    str r0, [sp, #4]
    str r4, [sp, #8]
    mov r0, #1
    mov r1, sp
    mov r7, #263
    svc #0
    ldr r0, =0x{log_off:08x}
    add r0, r5, r0
    ldr r1, =0x441
    ldr r2, =0x1a4
    mov r7, #5
    svc #0
    cmp r0, #0
    blt {label}_cleanup
    str r0, [sp, #12]
    mov r1, sp
    mov r2, #12
    mov r7, #4
    svc #0
    ldr r0, [sp, #12]
    mov r7, #6
    svc #0
{label}_cleanup:
    add sp, sp, #16
    ldr r12, =0x{slot_va:08x}
    add r12, r5, r12
    ldr r12, [r12]
    pop {{r0, r1, r2, r3, r4, r5, r7, lr}}
    bx r12
"""


def build(template_path, blobs, stock_roots, trace=False):
    raw = bytearray(template_path.read_bytes())
    with template_path.open("rb") as f:
        elf = ELFFile(f)
        phoff = elf.header.e_phoff
        phentsize = elf.header.e_phentsize
        segs = list(elf.iter_segments())
        dyn = next(s for s in segs if s["p_type"] == "PT_DYNAMIC")
        dyn_off = dyn["p_offset"]
        dyn_size = dyn["p_filesz"]
        tags = {}
        for i in range(dyn_size // 8):
            tag, val = struct.unpack_from("<II", raw, dyn_off + 8 * i)
            if tag == 0:
                break
            tags[tag] = (val, dyn_off + 8 * i)
        orig_init = tags[bt.DT_INIT][0]
        if 5 not in tags or bt.DT_SONAME not in tags:
            raise RuntimeError("template lacks DT_STRTAB/DT_SONAME")
        strtab_va = tags[5][0]
        strtab_file = None
        for s in segs:
            if s["p_type"] == "PT_LOAD" and s["p_vaddr"] <= strtab_va < s["p_vaddr"] + s["p_filesz"]:
                strtab_file = s["p_offset"] + (strtab_va - s["p_vaddr"])
                break
        if strtab_file is None:
            raise RuntimeError("cannot map DT_STRTAB")
        soname_off = tags[bt.DT_SONAME][0]
        old_start = strtab_file + soname_off
        old_end = raw.index(0, old_start)
        old_soname = bytes(raw[old_start:old_end])
        if len(old_soname) != len(bt.NEW_SONAME):
            raise RuntimeError(f"unexpected soname {old_soname!r}")
        # Parse the template's dynsym/dynstr/versym before patching anything.
        sec_dynsym = elf.get_section_by_name(".dynsym")
        sec_dynstr = elf.get_section_by_name(".dynstr")
        sec_versym = elf.get_section_by_name(".gnu.version")
        if sec_dynsym is None or sec_dynstr is None or sec_versym is None:
            raise RuntimeError("template lacks section tables")
        dynsym_off, dynsym_size = sec_dynsym["sh_offset"], sec_dynsym["sh_size"]
        dynstr_off, dynstr_size = sec_dynstr["sh_offset"], sec_dynstr["sh_size"]
        versym_off, versym_size = sec_versym["sh_offset"], sec_versym["sh_size"]
        # Patch soname in the template first so the dynstr copy below has it.
        raw[old_start:old_end] = bt.NEW_SONAME
        old_dynsym = bytes(raw[dynsym_off:dynsym_off + dynsym_size])
        old_dynstr = bytes(raw[dynstr_off:dynstr_off + dynstr_size])
        old_versym = bytes(raw[versym_off:versym_off + versym_size])
        if len(old_dynsym) % 16 or len(old_versym) != len(old_dynsym) // 16 * 2:
            raise RuntimeError("dynsym/versym size mismatch")
        old_count = len(old_dynsym) // 16
        # Compute the new segment address before assembling.
        load_end = max(s["p_vaddr"] + s["p_memsz"] for s in segs if s["p_type"] == "PT_LOAD")
        seg_vaddr = max(0x20000, bt.align(load_end, bt.PAGE))
        new_off = bt.align(len(raw), bt.PAGE)
        if (seg_vaddr % bt.PAGE) != (new_off % bt.PAGE):
            raise RuntimeError("segment alignment mismatch")
        if seg_vaddr != 0x20000:
            raise RuntimeError(f"unexpected new segment address {seg_vaddr:#x}")
        if EMBED_AUDIO:
            # Legacy v1-style embedded-audio path, retained only for local
            # experiments.  The shipped v3 build uses probe_mode below.
            bt.SOUNDS = HOOK_SOUNDS
            blobs = dict(blobs)
            blobs["wps"] = blobs["kasha"]
            words = {k: struct.unpack_from("<II", blobs[k], 0) for k, _, _ in HOOK_SOUNDS}
            for k, _, fn in HOOK_SOUNDS:
                for root in stock_roots:
                    sp = root / "share" / "avsystemsound" / fn
                    if sp.exists():
                        if struct.unpack_from("<II", sp.read_bytes(), 0) == words[k]:
                            raise RuntimeError(f"custom first bytes equal stock ({fn})")
            probe_mode = False
            data, pos = bt.build_data(blobs, probe_mode)
        else:
            blobs = {}
            words = {}
            probe_mode = True
            data, pos = bt.build_data({}, probe_mode)
        data = bytearray(data)

        def add_string(name, b):
            while len(data) % 4:
                data.extend(b"\0")
            pos[name] = len(data)
            data.extend(b)

        add_string("maps", b"/proc/self/maps\0")
        add_string("search", b"libObj.so\0")
        log_off = None
        vt_slots_va = vt_slots_page_off = None
        vt_begin_va = vt_fin_va = None
        if trace:
            add_string("evlog", b"/tmp/evall.bin\0")
            log_off = seg_vaddr + bt.DATA_OFF + pos["evlog"]
            add_string("vt_slots", struct.pack("<IIII", 0, 0, 0, 0))
            vt_slots_va = seg_vaddr + bt.DATA_OFF + pos["vt_slots"]
            vt_slots_page_off = vt_slots_va & ~0xFFF
            vt_begin_va = seg_vaddr + VT_BEGIN_REL
            vt_fin_va = seg_vaddr + VT_FIN_REL
        asm = bt.make_code_full(pos, probe_mode, orig_init, seg_vaddr, blobs, words)
        tail = "blx r12\nadd sp, sp, #16\npop {r4, r5, r6, r7, r8, pc}"
        if tail not in asm:
            raise RuntimeError("cannot find init epilogue")
        zero_cache = (
            f"ldr r12, =0x{CACHE_DELTA:08x}\n"
            "sub r12, r6, r12\n"
            "mov r0, #0\n"
            "str r0, [r12]\n"
        )
        asm = asm.replace(tail, "blx r12\n" + zero_cache +
                          "add sp, sp, #16\npop {r4, r5, r6, r7, r8, pc}", 1)
        init_code, _ = bt.assemble(asm)
        hook_off = bt.align(len(init_code), 4)
        hook_va = seg_vaddr + hook_off
        hook_asm = make_hook_asm(hook_va,
                                 seg_vaddr + bt.DATA_OFF + pos["maps"],
                                 seg_vaddr + bt.DATA_OFF + pos["search"],
                                 CACHE_DELTA, log_off,
                                 vt_slots_va, vt_slots_page_off,
                                 vt_begin_va, vt_fin_va)
        hook_code, _ = bt.assemble(hook_asm)
        vt_begin_code = vt_fin_code = b""
        if trace:
            if hook_off + len(hook_code) > VT_BEGIN_REL:
                raise RuntimeError("hook code overlaps vtable wrappers")
            vt_begin_code, _ = bt.assemble(make_vt_handler_asm(
                "vt_begin", vt_begin_va, log_off, vt_slots_va + 4, 0xCAFEB001))
            vt_fin_code, _ = bt.assemble(make_vt_handler_asm(
                "vt_fin", vt_fin_va, log_off, vt_slots_va + 8, 0xCAFEB002))
            if len(vt_begin_code) > VT_FIN_REL - VT_BEGIN_REL:
                raise RuntimeError(f"vt_begin too large {len(vt_begin_code):#x}")
            if VT_FIN_REL + len(vt_fin_code) > bt.DATA_OFF:
                raise RuntimeError("vt_fin too large")
        code_total = max(hook_off + len(hook_code),
                         VT_FIN_REL + len(vt_fin_code) if trace else 0)
        if code_total >= bt.DATA_OFF:
            raise RuntimeError(f"code too large {code_total:#x}")
        # Build new dynamic tables.
        new_dynstr = old_dynstr + HOOK_NAME + b"\0"
        new_name_off = len(old_dynstr)
        new_dynsym = old_dynsym + struct.pack(
            "<IIIBBH", new_name_off, hook_va, len(hook_code), 0x12, 0, 11)
        new_versym = old_versym + struct.pack("<H", 1)
        # SysV hash over all names (including new symbol).
        names = []
        for i in range(len(new_dynsym) // 16):
            st_name = struct.unpack_from("<I", new_dynsym, i * 16)[0]
            end = new_dynstr.find(b"\0", st_name)
            names.append(new_dynstr[st_name:end])
        nbucket = 256
        nchain = len(names)
        buckets = [0] * nbucket
        chains = [0] * nchain
        for i in range(1, nchain):
            h = sysv_hash(names[i]) % nbucket
            chains[i] = buckets[h]
            buckets[h] = i
        hash_bytes = struct.pack("<II", nbucket, nchain) + \
            struct.pack(f"<{nbucket}I", *buckets) + \
            struct.pack(f"<{nchain}I", *chains)
        full_data = bytearray(data)

        def add_table(b, alignment):
            pad = bt.align(len(full_data), alignment) - len(full_data)
            full_data.extend(b"\0" * pad)
            off = len(full_data)
            full_data.extend(b)
            return off

        dynstr_rel = add_table(new_dynstr, 4)
        dynsym_rel = add_table(new_dynsym, 4)
        versym_rel = add_table(new_versym, 2)
        hash_rel = add_table(hash_bytes, 4)
        data_va = seg_vaddr + bt.DATA_OFF
        new_strtab_va = data_va + dynstr_rel
        new_symtab_va = data_va + dynsym_rel
        new_versym_va = data_va + versym_rel
        new_hash_va = data_va + hash_rel
        # Patch the dynamic table entries.
        struct.pack_into("<I", raw, tags[5][1] + 4, new_strtab_va)
        struct.pack_into("<I", raw, tags[6][1] + 4, new_symtab_va)
        struct.pack_into("<I", raw, tags[10][1] + 4, len(new_dynstr))
        if 0x6ffffff0 not in tags:
            raise RuntimeError("template lacks DT_VERSYM")
        struct.pack_into("<I", raw, tags[0x6ffffff0][1] + 4, new_versym_va)
        gnu_hash_tag = 0x6ffffef5
        if gnu_hash_tag not in tags:
            raise RuntimeError("template lacks DT_GNU_HASH")
        struct.pack_into("<II", raw, tags[gnu_hash_tag][1], 4, new_hash_va)
        # Put code and the final data into the new segment.
        blob = bytearray(bt.DATA_OFF)
        blob[:len(init_code)] = init_code
        blob[hook_off:hook_off + len(hook_code)] = hook_code
        if trace:
            blob[VT_BEGIN_REL:VT_BEGIN_REL + len(vt_begin_code)] = vt_begin_code
            blob[VT_FIN_REL:VT_FIN_REL + len(vt_fin_code)] = vt_fin_code
        blob += full_data
        stack_idx = next((i for i, s in enumerate(segs) if s["p_type"] == "PT_GNU_STACK"), None)
        if stack_idx is None:
            raise RuntimeError("template lacks PT_GNU_STACK")
        ph_pos = phoff + stack_idx * phentsize
        raw[ph_pos:ph_pos + phentsize] = struct.pack(
            "<IIIIIIII", 1, new_off, seg_vaddr, seg_vaddr,
            len(blob), len(blob), 5, bt.PAGE)
        struct.pack_into("<I", raw, tags[bt.DT_INIT][1] + 4, seg_vaddr | 1)
        if len(raw) < new_off:
            raw.extend(b"\0" * (new_off - len(raw)))
        raw.extend(blob)
        meta = {
            "template": str(template_path),
            "new_soname": bt.NEW_SONAME.decode(),
            "orig_init": hex(orig_init),
            "new_init": hex(seg_vaddr | 1),
            "seg_vaddr": hex(seg_vaddr),
            "new_file_off": hex(new_off),
            "init_len": len(init_code),
            "hook_off": hex(hook_off),
            "hook_va": hex(hook_va),
            "hook_len": len(hook_code),
            "data_off": hex(bt.DATA_OFF),
            "data_len": len(full_data),
            "dynsym_count": nchain,
            "dynstr_va": hex(new_strtab_va),
            "dynsym_va": hex(new_symtab_va),
            "versym_va": hex(new_versym_va),
            "hash_va": hex(new_hash_va),
            "cache_got": hex(CACHE_GOT),
            "trace": bool(trace),
            "audio_embedded": bool(EMBED_AUDIO),
            "beep_public_id": hex(BEEP_WPS_PUSH),
            "event_capture_start": hex(EVENT_CAPTURE_START),
            "sound_file": "/setting/sounds/custom_shutter.bin",
            "vt_begin_va": hex(vt_begin_va) if vt_begin_va is not None else None,
            "vt_fin_va": hex(vt_fin_va) if vt_fin_va is not None else None,
            "vt_slots_va": hex(vt_slots_va) if vt_slots_va is not None else None,
            "vt_begin_len": len(vt_begin_code),
            "vt_fin_len": len(vt_fin_code),
        }
        return bytes(raw), meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", type=Path, default=bt.DEFAULT_TEMPLATE)
    ap.add_argument("--sounds", type=Path, default=HERE / "user_a1_sounds")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--meta", type=Path, default=None)
    ap.add_argument("--trace", action="store_true")
    args = ap.parse_args()
    if args.out is None:
        args.out = HERE / ("liba6500sound_trace.so" if args.trace else "liba6500sound_hook.so")
    if args.meta is None:
        args.meta = HERE / ("liba6500sound_trace.meta.json" if args.trace else "liba6500sound_hook.meta.json")
    blobs = {}
    if EMBED_AUDIO:
        for key, _, fn in bt.SOUNDS:
            blobs[key] = (args.sounds / fn).read_bytes()
        blobs["wps"] = blobs["kasha"]
    dso, meta = build(args.template, blobs, [HERE / "rootfs15"], trace=args.trace)
    args.out.write_bytes(dso)
    args.meta.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"wrote {args.out} ({len(dso)} bytes) hook_va={meta['hook_va']} hook_len={meta['hook_len']}")
    print(f"  init_len={meta['init_len']} data_len={meta['data_len']} dynsym={meta['dynsym_count']}")


if __name__ == "__main__":
    main()
