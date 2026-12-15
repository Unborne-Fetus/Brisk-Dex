"""Check the Android-only truck layout fallback; only mock save state is used."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

root = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("patch_android", root / "tools/patch-native-android.py")
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)
cc = os.environ.get("CC", "cc")
fixture = r"""
#include <assert.h>
#include <stddef.h>
#include <string.h>
typedef int bool8;
enum { LAYOUT_INSIDE_OF_TRUCK=4 };
struct MapLayout { int width,height; };
struct Header { int mapLayoutId;const struct MapLayout *mapLayout; };
static const struct MapLayout truck={5,4},town={20,16};
static struct Header gMapHeader;
static struct Save {
    struct { int mapGroup,mapNum; } location;
    struct { int x,y; } pos;
    int mapLayoutId;
    unsigned short mapView[16];
    unsigned trainerFlags;
} save,*gSaveBlock1Ptr=&save;
static int warp, last, visits;
static int UseContinueGameWarp(void) { return warp; }
static const struct Header *Overworld_GetMapHeaderByGroupAndId(int group,int id) {
    static const struct Header h[2]={{4,&truck},{5,&town}};
    assert(group==0 && id>=0 && id<=1);
    return &h[id];
}
static const struct MapLayout *GetMapLayout(int id) {
    last=id; assert(id>=4 && id<=6);
    return id==4?&truck:&town;
}
static void CpuFill16(int fill,void *ptr,size_t size) { assert(fill==0);memset(ptr,0,size); }
static void BriskRecordKantoMapVisit(void) { ++visits; }

static void LoadSaveblockMapHeader(void)
{
    gMapHeader = *Overworld_GetMapHeaderByGroupAndId(gSaveBlock1Ptr->location.mapGroup, gSaveBlock1Ptr->location.mapNum);
    gMapHeader.mapLayout = GetMapLayout(gSaveBlock1Ptr->mapLayoutId);
    BriskRecordKantoMapVisit();
}
int main(void) {
    save.mapLayoutId=4;save.pos.x=3;save.pos.y=1;save.mapView[0]=45;save.trainerFlags=913;
    LoadSaveblockMapHeader();
    assert(last==4 && save.pos.x==3 && save.pos.y==1 && save.mapView[0]==45);
#ifdef BRISK_ANDROID
    save.mapLayoutId=0;
    LoadSaveblockMapHeader();
    assert(last==4 && save.mapLayoutId==4 && save.pos.x==3 && save.pos.y==1 && save.mapView[0]==0);
    save.pos.x=-1;save.pos.y=8;save.mapView[0]=45;
    LoadSaveblockMapHeader();
    assert(last==4 && save.pos.x==2 && save.pos.y==2 && save.mapView[0]==0);
#endif
    save.location.mapNum=1;save.mapLayoutId=6;save.mapView[0]=12;
    LoadSaveblockMapHeader();
    assert(last==6 && save.mapLayoutId==6 && save.mapView[0]==12);
    save.location.mapNum=0;warp=1;save.mapLayoutId=5;save.mapView[0]=14;
    LoadSaveblockMapHeader();
    assert(last==5 && save.mapLayoutId==5 && save.mapView[0]==14 && save.trainerFlags==913);
    assert(visits>=3);
}
"""

@unittest.skipUnless(shutil.which(cc), "C compiler required")
class TruckSaveLayoutTest(unittest.TestCase):
    def test_cold_truck_layout_uses_authored_header_and_preserves_valid_data(self):
        patched = patch.patch_android_truck_save_layout(fixture)
        self.assertEqual(patch.patch_android_truck_save_layout(patched), patched)
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"control.c"
            src.write_text(patched)
            for flags in ([], ["-DBRISK_ANDROID"]):
                exe=Path(tmp)/"control"
                subprocess.run([cc,"-std=c11","-O2",*flags,str(src),"-o",str(exe)],check=True)
                subprocess.run([str(exe)],check=True)

if __name__ == "__main__":
    unittest.main()
