"""Compile the actual Android door adapter and its legacy fallback."""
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
class AndroidDoorAnimationTest(unittest.TestCase):
    def test_both_pointers_survive_open_and_close_tasks(self):
        original = """\
#include "global.h"
#define tFramesHi data[0]
#define tFramesLo data[1]
#define tGfxHi data[2]
#define tGfxLo data[3]
#define tX data[6]
#define tY data[7]
static struct DoorAnimFrame *seen_frames;
static struct DoorGraphics *seen_gfx;
static int seen_value;
static void AnimateDoorFrame(struct DoorGraphics *gfx, struct DoorAnimFrame *frames, s16 *data)
{
    seen_frames = frames;
    seen_gfx = gfx;
#ifdef BRISK_ANDROID
    seen_value = gfx->id + frames->time + tX + tY;
#else
    seen_value = tX + tY;
#endif
}
static void Task_AnimateDoor(u8 taskId)
{
    u16 *data = (u16*) gTasks[taskId].data;
    struct DoorAnimFrame *frames = (struct DoorAnimFrame *)(tFramesHi << 16 | tFramesLo);
    struct DoorGraphics *gfx = (struct DoorGraphics *)(tGfxHi << 16 | tGfxLo);

    AnimateDoorFrame(gfx, frames, gTasks[taskId].data);
}
static void StartDoorAnimationTask(u8 taskId, const struct DoorGraphics *gfx,
                                   const struct DoorAnimFrame *frames, u32 x, u32 y)
{
        s16 *data = gTasks[taskId].data;
        tX = x;
        tY = y;

        tFramesLo = (u32)frames;
        tFramesHi = (u32)frames >> 16;

        tGfxLo = (u32)gfx;
        tGfxHi = (u32)gfx >> 16;
}
int main(void)
{
#ifdef BRISK_ANDROID
    struct DoorGraphics *gfx = malloc(sizeof(*gfx));
    struct DoorAnimFrame *frames = malloc(2 * sizeof(*frames));
    if (!gfx || !frames || (uintptr_t)gfx <= UINT32_MAX
        || (uintptr_t)frames <= UINT32_MAX) return 6;
    gfx->id = 13;
    frames[0].time = 41;
    frames[1].time = 64;
    struct DoorAnimFrame *close_frames = frames + 1;
    const int open_value = 64, close_value = 93;
#else
    struct DoorGraphics *gfx = (struct DoorGraphics *)(uintptr_t)0x08128024u;
    struct DoorAnimFrame *frames = (struct DoorAnimFrame *)(uintptr_t)0x0813f124u;
    struct DoorAnimFrame *close_frames = (struct DoorAnimFrame *)(uintptr_t)0x0813f12au;
    const int open_value = 10, close_value = 16;
#endif
    StartDoorAnimationTask(0, gfx, frames, 3, 7);
    StartDoorAnimationTask(1, gfx, close_frames, 7, 9);
    Task_AnimateDoor(1);
    if (seen_gfx != gfx || seen_frames != close_frames || seen_value != close_value) return 1;
    Task_AnimateDoor(0);
    if (seen_gfx != gfx || seen_frames != frames || seen_value != open_value) return 2;
#ifdef BRISK_ANDROID
    free(frames);
    free(gfx);
#endif
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            (directory / "global.h").write_text(
                "#include <stdint.h>\n#include <stdlib.h>\n"
                "typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32;\n"
                "typedef int16_t s16; struct DoorGraphics { int id; };\n"
                "struct DoorAnimFrame { short time; }; struct Task { s16 data[16]; };\n"
                "static struct Task gTasks[2];\n")
            source = directory / "door.c"
            patched = PATCH.patch_android_door_animation(original)
            self.assertEqual(PATCH.patch_android_door_animation(patched), patched)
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
