import importlib.util
import json
import tempfile
import struct
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[2]
SCRIPT=ROOT/"tools"/"inspect_android_apk.py"
spec=importlib.util.spec_from_file_location("apk_probe",SCRIPT)
probe=importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
PIN=json.loads((ROOT/"tools"/"brisk-native-source.json").read_text())["brisk_commit"]

class AndroidArchiveTests(unittest.TestCase):
    @staticmethod
    def arm64_elf():
        header=bytearray(64)
        header[:6]=b"\x7fELF"+bytes([2,1])
        struct.pack_into("<HH",header,16,3,183)
        return bytes(header)

    def make_apk(self,root,core=False,bad_core=False):
        dest=root/"test.apk"
        with ZipFile(dest,"w") as archive:
            archive.writestr("lib/arm64-v8a/libbriskandroid.so",self.arm64_elf())
            if core:archive.writestr("lib/arm64-v8a/libbriskgame.so",
                b"not-a-game" if bad_core else self.arm64_elf())
        return dest
    def test_transport_only_is_not_playable(self):
        with tempfile.TemporaryDirectory() as temp:
            result=probe.inspect_apk(self.make_apk(Path(temp)),PIN)
            self.assertFalse(result["game_integrated"])
            self.assertEqual(result["missing_game_abis"],["arm64-v8a"])
    def test_core_is_required_for_every_target_abi(self):
        with tempfile.TemporaryDirectory() as temp:
            result=probe.inspect_apk(self.make_apk(Path(temp),core=True),PIN)
            self.assertTrue(result["game_integrated"])
    def test_fake_native_game_is_not_reported_as_integrated(self):
        with tempfile.TemporaryDirectory() as temp:
            result=probe.inspect_apk(self.make_apk(Path(temp),core=True,bad_core=True),PIN)
            self.assertFalse(result["game_integrated"])
            self.assertEqual(result["invalid_game_abis"],["arm64-v8a"])

    def test_loader_rejects_missing_sdl_dependency(self):
        with tempfile.TemporaryDirectory() as temp:
            apk=self.make_apk(Path(temp),core=True)
            def fake_readelf(args,**kwargs):
                command=args[2]
                if command=="-d":
                    output="(NEEDED) Shared library: [libSDL2.so]" if args[-1].endswith("libbriskgame.so") else ""
                elif command=="-l":
                    output="  LOAD 0x000000 0x000000 0x000000 0x1000 0x1000 R E 0x4000"
                else:
                    output=" 1: 00000000 24 FUNC GLOBAL DEFAULT 1 brisk_android_core_v1_entry"
                return SimpleNamespace(stdout=output,returncode=0)
            with patch.object(probe.subprocess,"run",side_effect=fake_readelf):
                result=probe.inspect_apk(apk,PIN,verify_loader=True)
                self.assertFalse(result["game_integrated"])
                self.assertTrue(any("needs missing libSDL2.so" in e for e in result["loader_errors"]))
                with ZipFile(apk,"a") as archive:
                    archive.writestr("lib/arm64-v8a/libSDL2.so",self.arm64_elf())
                result=probe.inspect_apk(apk,PIN,verify_loader=True)
                self.assertTrue(result["game_integrated"],result["loader_errors"])

    def test_loader_rejects_wx_anywhere_in_apk_in_both_readelf_formats(self):
        with tempfile.TemporaryDirectory() as temp:
            apk=self.make_apk(Path(temp),core=True)
            with ZipFile(apk,"a") as archive:
                archive.writestr("lib/arm64-v8a/libOptional.so",self.arm64_elf())
            for flags in ("RWE", "R W E"):
                def fake_readelf(args,**kwargs):
                    command=args[2]
                    if command=="-d":
                        output="Dynamic section:"
                    elif command=="-l":
                        permissions=flags if args[-1].endswith("libOptional.so") else "R E"
                        output=f"  LOAD 0x0 0x0 0x0 0x10 0x10 {permissions} 0x4000"
                    else:
                        output=" 1: 00000000 24 FUNC GLOBAL DEFAULT 1 brisk_android_core_v1_entry"
                    return SimpleNamespace(stdout=output,returncode=0)
                with self.subTest(flags=flags), patch.object(probe.subprocess,"run",side_effect=fake_readelf):
                    result=probe.inspect_apk(apk,PIN,verify_loader=True)
                    self.assertFalse(result["game_integrated"])
                    self.assertIn("arm64-v8a: libOptional.so has forbidden W+E PT_LOAD segments",
                                  result["loader_errors"])

    def test_rom_metadata_becomes_relocation_read_only_before_arm64_link(self):
        with patch.object(sys,"path",[str(ROOT/"tools"),*sys.path]):
            from android_compile_source import place_rom_metadata_in_relro
        original = ('@gf = internal constant ptr @target, section ".text.header_gf"\n'
                    '@rhh = internal constant ptr @target, section ".text.header_rhh"\n'
                    'define void @code() section ".text.other" { ret void }')
        moved=place_rom_metadata_in_relro(original)
        self.assertIn('section ".data.rel.ro.brisk_header_gf"',moved)
        self.assertIn('section ".data.rel.ro.brisk_header_rhh"',moved)
        self.assertIn('section ".text.other"',moved)
        self.assertEqual(moved.count("constant ptr @target"),2)
        self.assertEqual(place_rom_metadata_in_relro(moved),moved)

    def test_linker_keeps_iwram_code_outside_writable_reset_range(self):
        cc=shutil.which("cc")
        readelf=shutil.which("readelf")
        if not cc or not readelf:
            self.skipTest("GNU-compatible assembler and readelf are required")
        fixture = """
.section .text,"ax"
.byte 0
.section .iwram.code,"ax"
.globl fixture_iwram_code
fixture_iwram_code: .byte 0
.section .iwram.state,"aw"
.globl fixture_iwram_data
fixture_iwram_data: .quad 1
.section .brisk_game_data,"aw"
.quad 2
.section .brisk_game_bss,"aw",@nobits
.space 32
.section .data,"aw"
.quad 3
.bss
.space 8
.section .note.GNU-stack,"",@progbits
"""
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            source=root/"fixture.s"
            shared=root/"fixture.so"
            source.write_text(fixture)
            script=ROOT/"android-native"/"game-reset-android.ld"
            subprocess.run([cc,"-nostdlib","-shared","-Wl,-z,max-page-size=16384",
                            f"-Wl,-T,{script}","-o",str(shared),str(source)],
                           check=True,capture_output=True)
            program_headers=subprocess.check_output([readelf,"-W","-l",shared],text=True)
            flags=["".join(line.split()[6:-1]) for line in program_headers.splitlines()
                   if line.strip().startswith("LOAD ")]
            self.assertIn("RE",flags)
            self.assertIn("RW",flags)
            self.assertFalse(any("W" in f and "E" in f for f in flags))
            symbols=subprocess.check_output([readelf,"-W","-s",shared],text=True)
            addresses={fields[-1]: int(fields[1],16) for line in symbols.splitlines()
                       if len(fields:=line.split()) == 8 and fields[0].removesuffix(":").isdigit()}
            self.assertLess(addresses["fixture_iwram_code"],addresses["game_data_start"])
            self.assertLessEqual(addresses["game_data_start"],addresses["fixture_iwram_data"])
            self.assertLess(addresses["fixture_iwram_data"],addresses["game_data_end"])

    def test_reject_wrong_source_pin(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                probe.inspect_apk(self.make_apk(Path(temp)),"0"*40)

if __name__=="__main__":
    unittest.main()
