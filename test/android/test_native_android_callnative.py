"""Verify Android assembly, packed relocation, and rematch matching together."""
import importlib.util
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PATCH = load("android_patch", "patch-native-android.py")
ASM = load("android_assembly", "android_assemble.py")
CLANG = os.environ.get("CLANG", "clang")

# Native checkout's original event operands and predicate.
EVENTS = r"""
	.macro callnative func:req, requests_effects=0, waitstate=0
	.byte SCR_OP_CALLNATIVE
	.if \requests_effects == 0
	.4byte \func
	.else
	.4byte \func + ROM_SIZE
	.endif
	.if \waitstate
	waitstate implicit=1
	.endif
	.endm

	.macro gotonative func:req, requests_effects=0
	.byte SCR_OP_GOTONATIVE
	.if \requests_effects == 0
	.4byte \func
	.else
	.4byte \func + ROM_SIZE
	.endif
	.endm

"""
MATCHER = """
bool32 Script_MatchesCallNative(const u8 *script, void *funcPtr, bool32 requestEffects)
{
    if (script[0] != SCR_OP_CALLNATIVE)
        return FALSE;
    u32 callnativeFunc = (((((script[4] << 8) + script[3]) << 8) + script[2]) << 8) + script[1];
    u32 targetFunc = (u32)funcPtr;
    if (requestEffects)
#if PLATFORM_NATIVE
        targetFunc |= SCRIPT_TAG;
#else
        targetFunc |= 0xA000000;
#endif
#line 721
    if (callnativeFunc == targetFunc)
        return TRUE;
    return FALSE;
}

"""
ASSEMBLY = """
.set ROM_SIZE, 0x02000000
.set SCR_OP_CALLNATIVE, 0x23
.set SCR_OP_GOTONATIVE, 0x22
"""
BODY = """
.section .rodata
.global rematch, other
callnative rematch
callnative rematch, requests_effects=1
gotonative rematch
gotonative rematch, requests_effects=1
callnative other, requests_effects=1
"""


def rodata(data):
    offset = struct.unpack_from("<Q", data, 40)[0]
    entry_size, count, names_at = struct.unpack_from("<HHH", data, 58)
    row = lambda i: struct.unpack_from("<IIQQQQIIQQ", data, offset + i * entry_size)
    names = row(names_at)[4]
    for i in range(count):
        name_index, _, _, _, start, size, *_ = row(i)
        if data[names + name_index:].split(b"\0", 1)[0] == b".rodata":
            return data[start:start + size]
    raise AssertionError("assembler fixture produced no rodata")


@unittest.skipUnless(shutil.which("cc") and shutil.which(CLANG)
                     and struct.calcsize("P") == 8, "requires host C and AArch64 clang")
class AndroidCallNativeTest(unittest.TestCase):
    def test_effect_operands_match_after_real_packed_relocations(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            events = PATCH.patch_android_native_effect_operands(EVENTS)
            self.assertEqual(PATCH.patch_android_native_effect_operands(events), events)
            matcher = PATCH.patch_android_callnative_matcher(MATCHER)
            self.assertEqual(PATCH.patch_android_callnative_matcher(matcher), matcher)
            common_header = PATCH.patch_android_packed_pointer_readers(HEADER)
            (work / "global.h").write_text(common_header)
            for android in (True, False):
                basename = "android" if android else "legacy"
                source = work / (basename + ".S")
                obj = work / (basename + ".o")
                table = work / (basename + "-table.S")
                source.write_text(ASSEMBLY + (".set BRISK_ANDROID_ASM, 1\n" if android else "")
                                  + events + BODY)
                subprocess.run([CLANG, "--target=aarch64-linux-gnu", "-c",
                                str(source), "-o", str(obj)], check=True)
                ASM.encode_packed_pointers([obj], {}, "objcopy", table)
                payload = rodata(obj.read_bytes())
                addend = 1 if android else 0x02000000
                emitted = [line for line in table.read_text().splitlines()
                           if line.startswith(".quad rematch") or line.startswith(".quad other")]
                self.assertEqual(emitted, [".quad rematch +0", f".quad rematch +{addend}",
                                           f".quad other +{addend}"])
                self.assertEqual([payload[i] for i in range(0, len(payload), 5)],
                                 [0x23, 0x23, 0x22, 0x22, 0x23])
                self.assertEqual([int.from_bytes(payload[i+1:i+5], "little")
                                  for i in range(0, len(payload), 5)],
                                 [0xf0000000, 0xf0000001, 0xf0000000, 0xf0000001, 0xf0000002])
                if android:
                    body = ANDROID_MAIN.replace("__PAYLOAD__", ",".join(map(str, payload)))
                    extra = [str(table), "-DBRISK_ANDROID"]
                else:
                    body = LEGACY_MAIN
                    extra = ["-Wno-pointer-to-int-cast"]
                host = work / "host.c"
                host.write_text('#include "global.h"\n' + matcher + body)
                exe = work / basename
                subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                                str(host), *extra, "-o", str(exe)], check=True)
                subprocess.run([str(exe)], check=True)


HEADER = r"""
#include <stdint.h>
#include <stdbool.h>
typedef uint8_t u8;
typedef uint32_t u32;
typedef int bool32;
#define TRUE 1
#define FALSE 0
#define SCR_OP_CALLNATIVE 0x23
#define T1_READ_32(ptr) ((u32)((ptr)[0] | ((ptr)[1] << 8) | ((ptr)[2] << 16) | ((ptr)[3] << 24)))
#define T1_READ_PTR(ptr) (u8 *) T1_READ_32(ptr)
#define T2_READ_PTR(ptr) (void *) T2_READ_32(ptr)
#ifdef BRISK_ANDROID
#define SCRIPT_TAG ((uintptr_t)1)
#else
#define PLATFORM_NATIVE 1
#define SCRIPT_TAG 0x02000000u
#endif
static inline bool script_tag_is_set(uintptr_t pointer) { return (pointer & SCRIPT_TAG) != 0; }
static inline uintptr_t script_tag_strip(uintptr_t pointer) { return pointer & ~(uintptr_t)SCRIPT_TAG; }
"""

ANDROID_MAIN = r"""
// 4-byte alignment matches real AArch64 function symbol alignment.
__attribute__((aligned(4))) void rematch(void) {}
__attribute__((aligned(4))) void other(void) {}
static const u8 script[]={__PAYLOAD__};
int main(void) {
    const uintptr_t target=(uintptr_t)rematch;
    const u8 invalid[]={0x23,0xff,0xff,0xff,0xff};
    if (target <= UINT32_MAX) return 1;
    if (!Script_MatchesCallNative(script,(void *)target,FALSE)) return 2;
    if (Script_MatchesCallNative(script,(void *)target,TRUE)) return 3;
    if (!Script_MatchesCallNative(script+5,(void *)target,TRUE)) return 4;
    if (Script_MatchesCallNative(script+5,(void *)target,FALSE)) return 5;
    if (Script_MatchesCallNative(script+10,(void *)target,FALSE)) return 6;
    if (Script_MatchesCallNative(script+15,(void *)target,TRUE)) return 7;
    if (Script_MatchesCallNative(script+20,(void *)target,TRUE)) return 8;
    if (!Script_MatchesCallNative(script+20,(void *)other,TRUE)) return 9;
    if (Script_MatchesCallNative(invalid,(void *)target,TRUE)) return 10;
    if (BRISK_DECODE_PACKED_PTR(T1_READ_32(script+11)) != target) return 11;
    if (BRISK_DECODE_PACKED_PTR(T1_READ_32(script+16)) != (target | 1u)) return 12;
    return 0;
}
"""

LEGACY_MAIN = r"""
int main(void) {
    const uintptr_t target=0x08001000;
    const u8 plain[]={0x23,0x00,0x10,0x00,0x08};
    const u8 effect[]={0x23,0x00,0x10,0x00,0x0a};
    return !(Script_MatchesCallNative(plain,(void *)target,FALSE)
        && !Script_MatchesCallNative(plain,(void *)target,TRUE)
        && Script_MatchesCallNative(effect,(void *)target,TRUE)
        && !Script_MatchesCallNative(effect,(void *)target,FALSE));
}
"""


if __name__ == "__main__":
    unittest.main()
