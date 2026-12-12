"""Verify the Android cold-truck restore branch without accessing real saves."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("android_patch", ROOT / "tools/patch-native-android.py")
PATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PATCH)
CC = os.environ.get("CC", "cc")

FIXTURE = r"""
typedef unsigned char u8;
typedef unsigned char bool8;
enum { FALSE, TRUE, LAYOUT_INSIDE_OF_TRUCK=4 };
static struct { int mapLayoutId; } gMapHeader;
static int warp, authored, saved, restored, rebuilt, facingReset, loaded, sceneReady;
static struct { int x, y, introFlags; } player = {3,2,7};
static void LoadSaveblockMapHeader(void) {}
static void ClearDiveAndHoleWarps(void) {}
static int UseContinueGameWarp(void) {return warp;}
#ifdef BRISK_ANDROID
static void LoadObjEventTemplatesFromHeader(void) {authored++;}
#endif
static void LoadSaveblockObjEventScripts(void) {saved++;}
static void UnfreezeObjectEvents(void) {}
static void CB1_Overworld(void) {}
static void FieldCB_FadeTryShowMapPopup(void) {}
static void FieldCallback_UseFly(void) {}
static void (*gFieldCallback)(void);
static void SetMainCallback1(void (*f)(void)) {(void)f;}
static void ResumeMap(int x) {(void)x; sceneReady++;}
static void InitObjectEventsReturnToField(void) {restored++;}
static void RemoveFollowingPokemon(void) {}
static void UpdateFollowingPokemon(void) {}
#ifdef BRISK_ANDROID
static void ResetInitialPlayerAvatarState(void) {facingReset++;}
static void InitObjectEventsLocal(void) {if (sceneReady) rebuilt++;}
#endif
void CB2_ContinueSavedGame(void)
{
    LoadSaveblockMapHeader();
    ClearDiveAndHoleWarps();
    if (0)
        (void)authored;
    else
        LoadSaveblockObjEventScripts();

    UnfreezeObjectEvents();
    if (UseContinueGameWarp())
        loaded++;
    else
    {
        gFieldCallback = FieldCB_FadeTryShowMapPopup;
        SetMainCallback1(CB1_Overworld);
    }
}
static void ReturnToFieldLocal(u8 *state) {
    if (!*state)
    {
        ResumeMap(FALSE);
        InitObjectEventsReturnToField();
        if (gFieldCallback == FieldCallback_UseFly)
            RemoveFollowingPokemon();
        else
            UpdateFollowingPokemon();
        ++*state;
    }
}
int main(void)
{
    u8 state=0;
    gMapHeader.mapLayoutId=LAYOUT_INSIDE_OF_TRUCK;
    CB2_ContinueSavedGame();
    ReturnToFieldLocal(&state);
#ifdef BRISK_ANDROID
    if (authored!=1 || saved || rebuilt!=1 || facingReset!=1 || restored) return 1;
#else
    if (authored || saved!=1 || rebuilt || facingReset || restored!=1) return 1;
#endif
    if (player.x!=3 || player.y!=2 || player.introFlags!=7) return 2;
    state=0;
    ReturnToFieldLocal(&state); /* Same-map field return: one-shot consumed. */
    if (restored<1) return 3;
    int previous=restored;
    state=0;
    gMapHeader.mapLayoutId=3;
    CB2_ContinueSavedGame();
    ReturnToFieldLocal(&state);
    if (restored!=previous+1) return 4;
    previous=restored;
    gMapHeader.mapLayoutId=LAYOUT_INSIDE_OF_TRUCK;
    warp=1;
    CB2_ContinueSavedGame();
    state=0;
    ReturnToFieldLocal(&state);
    if (loaded!=1 || restored!=previous+1) return 5;
    return 0;
}
"""

@unittest.skipUnless(shutil.which(CC), "requires a host C compiler")
class ColdTruckResumeTest(unittest.TestCase):
    def test_truck_continue_uses_one_shot_object_rebuild_only_on_android(self):
        patched = PATCH.patch_android_cold_truck_resume(FIXTURE)
        self.assertEqual(PATCH.patch_android_cold_truck_resume(patched), patched)
        self.assertNotIn("ExecuteTruckSequence", patched)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "truck.c"
            source.write_text(patched)
            for flags in ([], ["-DBRISK_ANDROID=1"]):
                with self.subTest(flags=flags):
                    binary = Path(directory) / "truck"
                    subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror",
                                    *flags, str(source), "-o", str(binary)], check=True)
                    subprocess.run([str(binary)], check=True)
