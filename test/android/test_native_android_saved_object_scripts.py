"""Test Android cold-Continue script reload against real map array bounds."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "patch_native_android", ROOT / "tools/patch-native-android.py")
PATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PATCH)
CC = os.environ.get("CC", "cc")

SOURCE = """\
#include <stdint.h>
#include <stdlib.h>
typedef int32_t s32;
typedef uint32_t u32;
#define OBJECT_EVENT_TEMPLATES_COUNT 64
struct ObjectEventTemplate { int localId; const unsigned char *script; };
struct MapEvents { u32 objectEventCount; const struct ObjectEventTemplate *objectEvents; };
static struct { const struct MapEvents *events; } gMapHeader;
static struct { struct ObjectEventTemplate objectEventTemplates[OBJECT_EVENT_TEMPLATES_COUNT]; }
    save, *gSaveBlock1Ptr = &save;
void LoadSaveblockObjEventScripts(void)
{
    const struct ObjectEventTemplate *mapHeaderObjTemplates = gMapHeader.events->objectEvents;
    struct ObjectEventTemplate *savObjTemplates = gSaveBlock1Ptr->objectEventTemplates;
    s32 i;

    for (i = 0; i < OBJECT_EVENT_TEMPLATES_COUNT; i++)
        savObjTemplates[i].script = mapHeaderObjTemplates[i].script;
}

"""

MAIN = """\
static int check_map(u32 size)
{
    static const unsigned char map_script = 1, stale_script = 2;
    struct ObjectEventTemplate *map = size ? malloc(size * sizeof(*map)) : NULL;
    if (size && !map) return 1;
    for (u32 i = 0; i < size; i++) map[i].script = &map_script;
    const struct MapEvents events = { size, map };
    gMapHeader.events = &events;
    for (int i = 0; i < OBJECT_EVENT_TEMPLATES_COUNT; i++)
    {
        save.objectEventTemplates[i].script = &stale_script;
        save.objectEventTemplates[i].localId = i + 1;
    }
    LoadSaveblockObjEventScripts();
    for (u32 i = 0; i < OBJECT_EVENT_TEMPLATES_COUNT; i++)
    {
        const unsigned char *want = i < size ? &map_script : NULL;
        if (save.objectEventTemplates[i].script != want
            || save.objectEventTemplates[i].localId != (int)i + 1) return 2;
    }
    free(map);
    return 0;
}

int main(void)
{
#ifdef BRISK_ANDROID
    if (check_map(7) || check_map(0) || check_map(128)) return 3;
#else
    if (check_map(64)) return 4;
#endif
    return 0;
}
"""


@unittest.skipUnless(shutil.which(CC), "requires a host C compiler")
class AndroidSavedObjectScriptsTest(unittest.TestCase):
    def test_continue_rebind_uses_actual_object_count(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "map.c"
            patched = PATCH.patch_android_saved_object_scripts(SOURCE)
            self.assertEqual(PATCH.patch_android_saved_object_scripts(patched), patched)
            source.write_text(patched + MAIN)
            for mode, flags in (("android", ["-DBRISK_ANDROID=1"]), ("legacy", [])):
                with self.subTest(mode=mode):
                    exe = directory / mode
                    subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address", "-fno-pie", "-no-pie",
                        *flags, str(source), "-o", str(exe)], check=True)
                    # This regression checks memory bounds, not leaks.\n                    subprocess.run([str(exe)], check=True,\n                                   env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"})


if __name__ == "__main__":
    unittest.main()
