"""Exercise Stop/Start generations with the production JNI and core sources."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CPP = os.environ.get("CXX", "c++")
CC = os.environ.get("CC", "cc")
JAVAC = shutil.which("javac")
JAVA_HOME = (Path(os.environ["JAVA_HOME"]) if os.environ.get("JAVA_HOME")
             else Path(JAVAC).resolve().parents[1] if JAVAC else None)


@unittest.skipUnless(shutil.which(CPP) and shutil.which(CC) and JAVA_HOME
                     and (JAVA_HOME / "include/linux/jni_md.h").is_file(),
                     "requires host Linux C/C++ and JDK")
class AndroidLaunchGenerationTest(unittest.TestCase):
    def test_stop_before_and_after_activation_does_not_poison_restart(self):
        src = ROOT / "android-native/src"
        includes = ["-I" + str(ROOT / "android-native/include"),
                    "-I" + str(JAVA_HOME / "include"),
                    "-I" + str(JAVA_HOME / "include/linux")]
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            (work / "mock.cpp").write_text(MOCK)
            (work / "host.cpp").write_text(HOST)
            subprocess.run([CC, "-std=gnu17", "-fPIC", *includes,
                            '-DBRISK_SOURCE_COMMIT="' + '1' * 40 + '"',
                            "-Dbrisk_android_core_v1_entry=real_core_entry",
                            "-c", str(src / "game_core_adapter.c"), "-o", "core.o"],
                           cwd=work, check=True)
            subprocess.run([CPP, "-std=c++17", "-pthread", "-fPIC", "-shared",
                            *includes, "mock.cpp", "core.o", "-o", "libbriskgame.so"],
                           cwd=work, check=True)
            subprocess.run([CPP, "-std=c++17", "-pthread", "-Wall", "-Wextra", "-Werror",
                            *includes, "host.cpp", str(src / "jni_bridge.cpp"),
                            "-ldl", "-o", "harness"], cwd=work, check=True)
            subprocess.run([str(work / "harness")], cwd=work, check=True, timeout=10,
                           env={**os.environ, "LD_LIBRARY_PATH": str(work)})


MOCK = r"""
#include "brisk_android_core.h"
#include <atomic>
#include <condition_variable>
#include <mutex>

namespace {
std::mutex gate;
std::condition_variable changed;
bool hold=false, entered=false;
std::atomic<int> plays{0};
const brisk_android_core_v1 *core;
int run(const char *root, brisk_frame_sink sink, void *context) {
    {
        std::unique_lock<std::mutex> lock(gate);
        entered=true;
        changed.notify_all();
        changed.wait(lock, [] { return !hold; });
    }
    return core->run(root,sink,context);
}
}
extern "C" const brisk_android_core_v1 *real_core_entry();
extern "C" const brisk_android_core_v1 *brisk_android_core_v1_entry() {
    core=real_core_entry();
    static brisk_android_core_v1 adapter=*core;
    adapter.run=run;
    return &adapter;
}
extern "C" int brisk_android_game_main(int, char **) { ++plays; return 77; }
extern "C" int mock_plays() { return plays.load(); }
extern "C" void mock_hold() {
    const std::lock_guard<std::mutex> lock(gate);
    hold=true;
    entered=false;
}
extern "C" void mock_wait() {
    std::unique_lock<std::mutex> lock(gate);
    changed.wait(lock, [] { return entered; });
}
extern "C" void mock_release() {
    const std::lock_guard<std::mutex> lock(gate);
    hold=false;
    changed.notify_all();
}
"""

HOST = r"""
#include <jni.h>
#include <dlfcn.h>
#include <cassert>
#include <thread>
#include <atomic>
#include <cstring>
#include <cstdint>

#define JNI_METHOD(n) Java_com_briskemerald_briskdex_BriskNativeGamePlugin_##n
extern "C" jstring JNI_METHOD(nativeProbe)(JNIEnv *,jclass,jstring);
extern "C" jlong JNI_METHOD(nativeReserve)(JNIEnv *,jclass);
extern "C" jint JNI_METHOD(nativeRun)(JNIEnv *,jclass,jstring,jlong);
extern "C" void JNI_METHOD(nativeStop)(JNIEnv *,jclass,jlong);
extern "C" jboolean JNI_METHOD(nativeRunning)(JNIEnv *,jclass);
extern "C" void JNI_METHOD(nativeKeys)(JNIEnv *,jclass,jint);
extern "C" jint JNI_METHOD(nativeConfigure)(JNIEnv *,jclass,jint,jboolean,jboolean);

static const char *get(JNIEnv *,jstring s,jboolean *) {
    return reinterpret_cast<const char *>(s);
}
static void release(JNIEnv *,jstring,const char *) {}
static jstring string(JNIEnv *,const char *s) {
    // Probe must succeed; return an empty non-null sentinel only if it did.
    assert(s && !std::strlen(s));
    return reinterpret_cast<jstring>(static_cast<uintptr_t>(1));
}
int main() {
    JNINativeInterface_ ops={};
    ops.GetStringUTFChars=get;
    ops.ReleaseStringUTFChars=release;
    ops.NewStringUTF=string;
    JNIEnv env{&ops};
    char commit[]="1111111111111111111111111111111111111111", root[]="/isolated/test";
    jstring path=reinterpret_cast<jstring>(root);
    assert(JNI_METHOD(nativeProbe)(&env,nullptr,reinterpret_cast<jstring>(commit)));
    // JNI tables are immutable and each worker gets its own synthetic JNIEnv.
    // Simulate an idle Status/probe thread overlapping Android lifecycle calls.
    std::atomic<unsigned> ready{0};
    auto rendezvous=[&] {
        ready.fetch_add(1);
        while (ready.load()!=2) std::this_thread::yield();
    };
    std::thread prober([&] {
        JNIEnv local{&ops};
        rendezvous();
        for (int i=0;i<1000;i++)
            assert(JNI_METHOD(nativeProbe)(&local,nullptr,reinterpret_cast<jstring>(commit)));
    });
    std::thread lifecycle([&] {
        JNIEnv local{&ops};
        rendezvous();
        for (int i=0;i<10000;i++) {
            JNI_METHOD(nativeKeys)(&local,nullptr,0);
            assert(JNI_METHOD(nativeConfigure)(&local,nullptr,1,JNI_FALSE,JNI_FALSE)==0);
        }
    });
    prober.join();
    lifecycle.join();
    auto *lib=dlopen("libbriskgame.so",RTLD_NOW);
    assert(lib);
    const auto hold=reinterpret_cast<void(*)()>(dlsym(lib,"mock_hold"));
    const auto wait=reinterpret_cast<void(*)()>(dlsym(lib,"mock_wait"));
    const auto unhold=reinterpret_cast<void(*)()>(dlsym(lib,"mock_release"));
    const auto plays=reinterpret_cast<int(*)()>(dlsym(lib,"mock_plays"));
    assert(hold && wait && unhold && plays);

    const auto one=JNI_METHOD(nativeReserve)(&env,nullptr);
    assert(one && !JNI_METHOD(nativeReserve)(&env,nullptr));
    JNI_METHOD(nativeStop)(&env,nullptr,one);
    assert(!JNI_METHOD(nativeRunning)(&env,nullptr));
    const auto two=JNI_METHOD(nativeReserve)(&env,nullptr);
    assert(two && two!=one);
    // A worker for the canceled generation and stale Stop cannot kill a later launch.
    assert(JNI_METHOD(nativeRun)(&env,nullptr,path,one)==0 && plays()==0);
    JNI_METHOD(nativeStop)(&env,nullptr,one);
    hold();
    int result=-1;
    std::thread worker([&] { result=JNI_METHOD(nativeRun)(&env,nullptr,path,two); });
    wait();
    assert(JNI_METHOD(nativeRunning)(&env,nullptr));
    // This is the exact gap: JNI reports running, but actual core has not entered.
    JNI_METHOD(nativeStop)(&env,nullptr,two);
    unhold();
    worker.join();
    assert(result==0 && plays()==0 && !JNI_METHOD(nativeRunning)(&env,nullptr));

    const auto three=JNI_METHOD(nativeReserve)(&env,nullptr);
    assert(three && three!=two);
    assert(JNI_METHOD(nativeRun)(&env,nullptr,path,three)==77 && plays()==1);
    assert(!JNI_METHOD(nativeRunning)(&env,nullptr));
}
"""


if __name__ == "__main__":
    unittest.main()
