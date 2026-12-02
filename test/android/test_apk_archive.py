import importlib.util
import json
import tempfile
import struct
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

    def test_loader_rejects_writable_executable_game_segment(self):
        with tempfile.TemporaryDirectory() as temp:
            apk=self.make_apk(Path(temp),core=True)
            def fake_readelf(args,**kwargs):
                command=args[2]
                if command=="-d":
                    output=""
                elif command=="-l":
                    flags="RWE" if args[-1].endswith("libbriskgame.so") else "RW"
                    output=("  LOAD 0x000000 0x000000 0x000000 0x1000 0x1000 R E 0x4000\n"
                            f"  LOAD 0x004000 0x004000 0x004000 0x1000 0x1000 {flags} 0x4000")
                else:
                    output=" 1: 00000000 24 FUNC GLOBAL DEFAULT 1 brisk_android_core_v1_entry"
                return SimpleNamespace(stdout=output,returncode=0)
            with patch.object(probe.subprocess,"run",side_effect=fake_readelf):
                result=probe.inspect_apk(apk,PIN,verify_loader=True)
            self.assertFalse(result["game_integrated"])
            self.assertEqual(result["loader_errors"],
                ["arm64-v8a: libbriskgame.so has a writable and executable LOAD segment"])

    def test_reject_wrong_source_pin(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ValueError):
                probe.inspect_apk(self.make_apk(Path(temp)),"0"*40)

if __name__=="__main__":
    unittest.main()
