#!/usr/bin/env python3
"""Inspect an actual APK; never confuse JNI bridge packaging with the game core."""
import argparse
import json
import re
import struct
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

def is_arm64_shared_elf(data):
    """Check ELF64 LE / ET_DYN / AArch64, not merely a .so filename."""
    if len(data)<64 or data[:4]!=b"\x7fELF" or data[4]!=2 or data[5]!=1:
        return False
    kind,machine=struct.unpack_from("<HH",data,16)
    return kind==3 and machine==183

# Public NDK libraries used by SDL, libc and the native game. Other libraries
# must be provided in the APK for the same ABI (including libc++_shared).
ANDROID_SYSTEM_LIBS = {
    "libc.so", "libm.so", "libdl.so", "liblog.so", "libandroid.so",
    "libEGL.so", "libGLESv1_CM.so", "libGLESv2.so", "libGLESv3.so",
    "libOpenSLES.so", "libaaudio.so", "libvulkan.so", "libjnigraphics.so",
    "libz.so", "libmediandk.so", "libnativewindow.so", "libcamera2ndk.so",
    "libbinder_ndk.so", "libstdc++.so", "libatomic.so",
}

def inspect_loader_closure(archive, abi, readelf="readelf"):
    """Check packaged dynamic dependencies and linker-compatible ELF metadata."""
    prefix=f"lib/{abi}/"
    members={Path(name).name:name for name in archive.namelist()
             if name.startswith(prefix) and name.endswith(".so")}
    pending=sorted(members.keys() | {"libbriskandroid.so", "libbriskgame.so"})
    checked=set()
    problems=[]
    dependencies={}
    with tempfile.TemporaryDirectory() as tmp:
        while pending:
            name=pending.pop()
            if name in checked:
                continue
            checked.add(name)
            if name not in members:
                problems.append(f"{abi}: missing {name}")
                continue
            data=archive.read(members[name])
            if not is_arm64_shared_elf(data):
                problems.append(f"{abi}: {name} is not an ARM64 shared ELF")
                continue
            path=Path(tmp)/name
            path.write_bytes(data)
            try:
                dynamic=subprocess.run([readelf,"-W","-d",str(path)],check=True,
                    capture_output=True,text=True).stdout
                segments=subprocess.run([readelf,"-W","-l",str(path)],check=True,
                    capture_output=True,text=True).stdout
            except (OSError, subprocess.CalledProcessError) as exc:
                problems.append(f"{abi}: cannot inspect {name}: {exc}")
                continue
            needed=re.findall(r"\(NEEDED\).*?\[([^\]]+)\]",dynamic)
            dependencies[name]=needed
            if "There is no dynamic section" in dynamic:
                problems.append(f"{abi}: {name} has no dynamic section")
            if re.search(r"\(TEXTREL\)|\(FLAGS\).*\bTEXTREL\b",dynamic):
                problems.append(f"{abi}: {name} has forbidden text relocations")
            load_segments=[line.split() for line in segments.splitlines()
                           if line.strip().startswith("LOAD ")]
            if not load_segments or any(int(line[-1],16)<0x4000 for line in load_segments):
                problems.append(f"{abi}: {name} is not 16 KiB page compatible")
            # GNU and LLVM readelf can spell these 'RWE' or 'R W E'.
            if any("W" in "".join(line[6:-1]) and "E" in "".join(line[6:-1])
                   for line in load_segments):
                problems.append(f"{abi}: {name} has forbidden W+E PT_LOAD segments")
            for dependency in needed:
                if dependency in members:
                    pending.append(dependency)
                elif dependency not in ANDROID_SYSTEM_LIBS:
                    problems.append(f"{abi}: {name} needs missing {dependency}")
            if name=="libbriskgame.so":
                symbols=subprocess.run([readelf,"-W","--dyn-syms",str(path)],
                    capture_output=True,text=True)
                if symbols.returncode or not any(
                    "brisk_android_core_v1_entry" in line and " UND " not in line
                    and " GLOBAL " in line and " DEFAULT " in line
                    for line in symbols.stdout.splitlines()):
                    problems.append(f"{abi}: native game ABI entry point not exported")
    return dependencies, sorted(set(problems))

def inspect_apk(apk, expected_commit, *, verify_loader=False, readelf="readelf"):
    if not re.fullmatch(r"[a-f0-9]{40}", expected_commit):
        raise ValueError("Expected full pinned Brisk source SHA")
    with ZipFile(apk) as archive:
        entries=set(archive.namelist())
        native={x for x in entries if re.fullmatch(r"lib/[^/]+/libbriskandroid\.so",x)}
        cores={x for x in entries if re.fullmatch(r"lib/[^/]+/libbriskgame\.so",x)}
        architectures=sorted({p.split("/")[1] for p in native})
        core_architectures=sorted({p.split("/")[1] for p in cores})
        pinned_data=json.loads((Path(__file__).resolve().parent/"brisk-native-source.json").read_text())
        if pinned_data["brisk_commit"]!=expected_commit:
            raise ValueError("APK build was not inspected against the pinned source revision")
        missing=sorted(set(architectures)-set(core_architectures))
        invalid=sorted(path.split("/")[1] for path in cores
            if not is_arm64_shared_elf(archive.read(path)))
        # A mislabeled ARMv7 or placeholder file may not claim game parity.
        wrong_abi=sorted(abi for abi in core_architectures if abi!="arm64-v8a")
        valid=bool(architectures) and not missing and not invalid and not wrong_abi and bool(cores)
        dependencies,loader_errors={},[]
        if verify_loader:
            packaged_abis={m.group(1) for name in entries
                           if (m:=re.fullmatch(r"lib/([^/]+)/[^/]+\.so",name))}
            for abi in sorted(packaged_abis-set(architectures)):
                loader_errors.append(f"{abi}: native libraries are packaged without a JNI transport")
            for abi in architectures:
                dependencies[abi],errors=inspect_loader_closure(archive,abi,readelf)
                loader_errors.extend(errors)
            valid=valid and not loader_errors
        return {
            "loader_check_performed":verify_loader,
            "loader_dependencies":dependencies,
            "loader_errors":loader_errors,
            "app":"Pokemon Brisk Emerald",
            "brisk_source_commit":expected_commit,
            "native_transport_abis":architectures,
            "native_game_abis":core_architectures,
            "missing_game_abis":missing,
            "invalid_game_abis":sorted(set(invalid+wrong_abi)),
            "game_integrated":valid,
            "meaning":"Presence of a native game library is necessary, not sufficient: gameplay and native save testing are also required."
        }

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk",type=Path)
    parser.add_argument("--expected-commit",required=True)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--require-game",action="store_true")
    parser.add_argument("--verify-loader",action="store_true")
    parser.add_argument("--readelf",default="readelf")
    args=parser.parse_args()
    report=inspect_apk(args.apk,args.expected_commit,verify_loader=args.verify_loader,readelf=args.readelf)
    if args.output:
        args.output.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    if not report["native_transport_abis"]:
        parser.exit(2,"APK missing Android native JNI transport\n")
    if args.require_game and not report["game_integrated"]:
        parser.exit(3,"APK native game validation failed; review missing or invalid libraries and loader errors above\n")

if __name__=="__main__":
    main()
