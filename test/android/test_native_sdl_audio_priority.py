"""Link the actual Brisk replacement for SDL's Java-only audio priority hook."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CC = os.environ.get("CC", "cc")


@unittest.skipUnless(shutil.which(CC), "requires a C compiler and GNU-compatible linker")
class AndroidAudioPriorityTest(unittest.TestCase):
    def test_sdl_audio_thread_priority_never_calls_java_hook(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "SDL_thread.h").write_text(
                "typedef enum { SDL_THREAD_PRIORITY_HIGH=2, "
                "SDL_THREAD_PRIORITY_TIME_CRITICAL=3 } SDL_ThreadPriority;"
                "int SDL_SetThreadPriority(SDL_ThreadPriority priority);")
            vendor = root / "vendor.c"
            vendor.write_text(
                '#include "SDL_thread.h"\n'
                "#include <stdlib.h>\n"
                "int observed;\n"
                "void Android_JNI_AudioSetThreadPriority(int capture, int id)"
                "{(void)capture; (void)id; abort();}\n"
                "int SDL_SetThreadPriority(SDL_ThreadPriority p){observed=p; return 0;}\n")
            caller = root / "caller.c"
            caller.write_text(
                "extern void Android_JNI_AudioSetThreadPriority(int capture, int id);\n"
                "extern int observed;\n"
                "int main(void) {"
                "Android_JNI_AudioSetThreadPriority(0, 2); if (observed != 3) return 1;"
                "Android_JNI_AudioSetThreadPriority(1, 3); return observed != 2; }\n")
            executable = root / "audio-priority"
            subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror",
                "-I", str(root), str(caller), str(vendor),
                str(ROOT / "android-native/src/sdl_audio_priority_android.c"),
                "-Wl,--wrap=Android_JNI_AudioSetThreadPriority", "-o", str(executable)],
                check=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    unittest.main()
