"""Exercise real Android task follow-up callbacks and the legacy branch."""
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

# Minimal task.c fixture preserving the port's exact transformation anchors.
SOURCE = """\
#include "global.h"
#include "task.h"

COMMON_DATA struct Task gTasks[NUM_TASKS] = {0};

static void InsertTask(u8 newTaskId);
static void TaskDummy(u8 id) { (void)id; }

void ResetTasks(void)
{
    u8 i;

    for (i = 0; i < NUM_TASKS; i++)
    {
        gTasks[i].isActive = FALSE;
        gTasks[i].func = TaskDummy;
        gTasks[i].prev = i;
        gTasks[i].next = i + 1;
        gTasks[i].priority = -1;
        memset(gTasks[i].data, 0, sizeof(gTasks[i].data));
    }

    gTasks[0].prev = HEAD_SENTINEL;
    gTasks[NUM_TASKS - 1].next = TAIL_SENTINEL;
}

u8 CreateTask(TaskFunc func, u8 priority)
{
    u8 i;

    for (i = 0; i < NUM_TASKS; i++)
    {
        if (!gTasks[i].isActive)
        {
            gTasks[i].func = func;
            gTasks[i].priority = priority;
            InsertTask(i);
            memset(gTasks[i].data, 0, sizeof(gTasks[i].data));
            gTasks[i].isActive = TRUE;
            return i;
        }
    }

    return 0;
}

static void InsertTask(u8 id) { (void)id; }
void SetTaskFuncWithFollowupFunc(u8 taskId, TaskFunc func, TaskFunc followupFunc)
{
    u8 followupFuncIndex = NUM_TASK_DATA - 2; // Should be const.

    gTasks[taskId].data[followupFuncIndex] = (s16)((u32)followupFunc);
    gTasks[taskId].data[followupFuncIndex + 1] = (s16)((u32)followupFunc >> 16); // Store followupFunc as two half-words in the data array.
    gTasks[taskId].func = func;
}

void SwitchTaskToFollowupFunc(u8 taskId)
{
    u8 followupFuncIndex = NUM_TASK_DATA - 2; // Should be const.

    gTasks[taskId].func = (TaskFunc)((u16)(gTasks[taskId].data[followupFuncIndex]) | (gTasks[taskId].data[followupFuncIndex + 1] << 16));
}

"""


@unittest.skipUnless(shutil.which(CC) and struct.calcsize("P") == 8,
                     "requires a 64-bit host C compiler")
class AndroidTaskFollowupTest(unittest.TestCase):
    def test_followups_own_full_width_values_per_task(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            (directory / "global.h").write_text(
                "#include <stdint.h>\n#include <string.h>\n"
                "typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32;\n"
                "typedef int16_t s16;\n#define COMMON_DATA\n"
                "#define TRUE 1\n#define FALSE 0\n")
            (directory / "task.h").write_text("""\
#define NUM_TASKS 16
#define NUM_TASK_DATA 16
#define HEAD_SENTINEL 0xFE
#define TAIL_SENTINEL 0xFF
typedef void (*TaskFunc)(u8);
struct Task { TaskFunc func; u8 isActive, prev, next, priority; s16 data[16]; };
""")
            source = directory / "task.c"
            patched = PATCH.patch_android_task_followup(SOURCE)
            self.assertEqual(PATCH.patch_android_task_followup(patched), patched)
            source.write_text(patched + """\
static unsigned result;
static void MenuInput(u8 id) { result = 100 + id; }
static void MenuSave(u8 id) { result = 200 + id; }
int main(void)
{
    ResetTasks();
    u8 a = CreateTask(TaskDummy, 2);
    u8 b = CreateTask(TaskDummy, 3);
    if (a == b) return 1;
#ifdef BRISK_ANDROID
    if ((uintptr_t)MenuInput <= UINT32_MAX || (uintptr_t)MenuSave <= UINT32_MAX)
        return 2;
    gTasks[a].data[14] = 13;
    gTasks[a].data[15] = 17;
    SetTaskFuncWithFollowupFunc(a, TaskDummy, MenuInput);
    SetTaskFuncWithFollowupFunc(b, TaskDummy, MenuSave);
    if (gTasks[a].func != TaskDummy || gTasks[a].data[14] != 13
        || gTasks[a].data[15] != 17) return 3;
    SwitchTaskToFollowupFunc(b);
    gTasks[b].func(b);
    if (result != 200u + b) return 4;
    SwitchTaskToFollowupFunc(a);
    gTasks[a].func(a);
    if (result != 100u + a) return 5;
    SetTaskFuncWithFollowupFunc(a, TaskDummy, MenuSave);
    SwitchTaskToFollowupFunc(a);
    gTasks[a].func(a);
    if (result != 200u + a) return 6;
    gTasks[a].isActive = FALSE;
    if (CreateTask(TaskDummy, 4) != a || sBriskAndroidTaskFollowup[a] != NULL)
        return 7;
    ResetTasks();
    if (sBriskAndroidTaskFollowup[b] != NULL) return 8;
#else
    const uintptr_t legacy = 0x0812f134u;
    SetTaskFuncWithFollowupFunc(a, MenuInput, (TaskFunc)legacy);
    if (gTasks[a].func != MenuInput || (u16)gTasks[a].data[14] != 0xf134u
        || (u16)gTasks[a].data[15] != 0x0812u) return 9;
    SwitchTaskToFollowupFunc(a);
    if ((uintptr_t)gTasks[a].func != legacy) return 10;
    SetTaskFuncWithFollowupFunc(b, MenuSave, (TaskFunc)legacy);
    if (gTasks[b].func != MenuSave) return 11;
#endif
    return 0;
}
""")
            for mode, flags in (("android", ["-DBRISK_ANDROID=1"]), ("legacy", [])):
                with self.subTest(mode=mode):
                    exe = directory / mode
                    subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror",
                        "-Wno-pointer-to-int-cast", "-Wno-int-to-pointer-cast",
                        *flags, str(source), "-o", str(exe)], check=True)
                    subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    unittest.main()
