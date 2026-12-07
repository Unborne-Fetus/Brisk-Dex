"""Compile the exact Android animation source transform with real wide pointers."""
import importlib.util
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "patch_native_android", ROOT / "tools/patch-native-android.py")
PATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PATCH)
CC = os.environ.get("CC", "cc")


@unittest.skipUnless(shutil.which(CC) and struct.calcsize("P") == 8,
                     "requires a 64-bit host C compiler")
class AndroidMonAnimationTest(unittest.TestCase):
    def test_front_back_roundtrip_and_preserve_legacy_path(self):
        original = """\
#include "global.h"
#define tPtrHi data[1]
#define tPtrLo data[2]
#define tAnimId data[3]
#define tSpeciesId data[5]
#define ANIM_SPRITE(taskId) ((struct Sprite *)((gTasks[taskId].tPtrHi << 16) | ((u16)gTasks[taskId].tPtrLo)))
static struct Sprite *last_sprite;
static void Task_HandleMonAnimation(u8 taskId)
{
    struct Sprite *sprite = ANIM_SPRITE(taskId);
    last_sprite = sprite;
#ifdef BRISK_ANDROID
    if (sprite && (uintptr_t)sprite > UINT32_MAX && gTasks[taskId].tAnimId != 3)
        sprite->marker++;
#endif
}
static void LaunchFront(u8 taskId, struct Sprite *sprite)
{
    gTasks[taskId].tPtrHi = (u32)(sprite) >> 16;
    gTasks[taskId].tPtrLo = (u32)(sprite);
    gTasks[taskId].tAnimId = 1;
}
static void LaunchBack(u8 taskId, struct Sprite *sprite)
{
    gTasks[taskId].tPtrHi = (u32)(sprite) >> 16;
    gTasks[taskId].tPtrLo = (u32)(sprite);
    gTasks[taskId].tAnimId = 2;
}
int main(void)
{
#ifdef BRISK_ANDROID
    struct Sprite *real = malloc(sizeof(*real));
    if (!real || (uintptr_t)real <= UINT32_MAX) return 6;
    real->marker = 40;
#else
    struct Sprite *real = (struct Sprite *)(uintptr_t)0x0200c788u;
#endif
    LaunchFront(0, real);
    LaunchBack(1, real);
    Task_HandleMonAnimation(0);
    if (last_sprite != real || gTasks[0].tAnimId != 1) return 1;
    Task_HandleMonAnimation(1);
    if (last_sprite != real || gTasks[1].tAnimId != 2) return 2;
#ifdef BRISK_ANDROID
    if (real->marker != 42) return 3;
    free(real);
    /* Tombstone-shaped address: verify reconstruction without dereference. */
    real = (struct Sprite *)(uintptr_t)UINT64_C(0x00007c388ca2c788);
    LaunchFront(0, real);
    gTasks[0].tAnimId = 3;
    Task_HandleMonAnimation(0);
    if (last_sprite != real) return 4;
#endif
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            (directory / "global.h").write_text(
                "#include <stdint.h>\n#include <stdlib.h>\n"
                "typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32;\n"
                "struct Sprite { int marker; }; struct Task { int16_t data[16]; };\n"
                "static struct Task gTasks[2];\n")
            source = directory / "animation.c"
            patched = PATCH.patch_android_mon_animation(original)
            self.assertEqual(PATCH.patch_android_mon_animation(patched), patched)
            source.write_text(patched)
            for kind, flags in (("android", ["-DBRISK_ANDROID=1"]), ("desktop", [])):
                with self.subTest(kind=kind):
                    executable = directory / kind
                    subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-int-to-pointer-cast", "-Wno-pointer-to-int-cast",
                        *flags, str(source), "-o", str(executable)], check=True)
                    subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
