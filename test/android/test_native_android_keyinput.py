"""Check the patched Android and desktop keypad branches with executable C."""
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


@unittest.skipUnless(shutil.which(CC), "requires a host C compiler")
class AndroidKeyInputTest(unittest.TestCase):
    def test_zero_pressed_keys_write_ones_into_the_active_low_register(self):
        original = """#include <stdint.h>

#define INPUT_SOURCE_HOST 1
#define INPUT_KEYS_MASK 0x3ffu
struct { int initialised, source; uint16_t script_keys; } state = {1, 0, 9};
int brisk_reader_started = 1;
int brisk_keys;
uint16_t android_keys, host_keys, raw_keyinput;
int SDL_AtomicGet(int *v) { return *v; }
uint16_t read_host_keys(void) { return host_keys; }
uint16_t brisk_android_keymask(void) { return android_keys; }
uint16_t overlay_game_keys(uint16_t keys) { return keys; }
uint16_t input_keys_to_keyinput(uint16_t keys_active_high) {
    return (uint16_t)(~keys_active_high & INPUT_KEYS_MASK);
}
static void write_keyinput(uint16_t keys_active_high) {
    raw_keyinput = input_keys_to_keyinput(keys_active_high);
}
void input_update_keyinput(void)
{
    if (!state.initialised)
        return;
    const uint16_t keys = state.source == INPUT_SOURCE_HOST ? read_host_keys()
        : brisk_reader_started ? (uint16_t)SDL_AtomicGet(&brisk_keys) : state.script_keys;
    write_keyinput(overlay_game_keys(keys));
}
int main(void)
{
#ifdef BRISK_ANDROID
    brisk_keys = 0x0f; /* Must not be used on Android. */
#else
    android_keys = 0x0f; /* Must not be used on desktop. */
#endif
    input_update_keyinput();
    if (raw_keyinput != 0x3ffu) return 1; /* Reset I/O starts at zero, not released. */
#ifdef BRISK_ANDROID
    android_keys = 1;
#else
    brisk_keys = 1;
#endif
    input_update_keyinput();
    if (raw_keyinput != 0x3feu) return 2; /* A only, not the soft-reset chord. */
#ifdef BRISK_ANDROID
    android_keys = 0;
#else
    brisk_keys = 0;
#endif
    input_update_keyinput();
    if (raw_keyinput != 0x3ffu) return 3;
#ifndef BRISK_ANDROID
    brisk_reader_started = 0;
    input_update_keyinput();
    if (raw_keyinput != 0x3f6u) return 4; /* Existing scripted desktop input. */
#endif
    state.source = INPUT_SOURCE_HOST;
    host_keys = 0x10;
    input_update_keyinput();
    return raw_keyinput != 0x3efu;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            source = directory / "keyinput.c"
            source.write_text(PATCH.patch_android_key_update(original))
            for kind, flags in (("android", ["-DBRISK_ANDROID=1"]), ("desktop", [])):
                with self.subTest(kind=kind):
                    executable = directory / kind
                    subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        *flags, str(source), "-o", str(executable)], check=True)
                    subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
