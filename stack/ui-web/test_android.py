# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Build an APK from a ui-web ABI fixture and test it in the Android emulator.

Requires Python 3 and an Android SDK with platform android-36, build-tools 36.0.0,
platform-tools, emulator, cmdline-tools and a matching system image, plus
javac/keytool. Everything
built, including the test keystore and private AVD, lives outside the repo.
"""

import argparse
import importlib.util
import os
from pathlib import Path
import socket
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import zipfile

from test_islands import number, odd, wasm_section

HERE = Path(__file__).resolve().parent
ANDROID = HERE / "android"
SYSTEM_IMAGE = "system-images;android-36;default;arm64-v8a"
APP_ID = "org.openrattle.testapp"
TEST_PACKAGE = "org.openrattle.ui.test"
TEST_RUNNER = TEST_PACKAGE + "/" + TEST_PACKAGE + ".UiTest"


def load_build():
    spec = importlib.util.spec_from_file_location("rattle_android_build", ANDROID / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_test_apk(build, output, keystore, signing, app_id):
    sdk = build.sdk_root()
    android_jar = sdk / "platforms" / build.PLATFORM / "android.jar"
    tools = sdk / "build-tools" / build.BUILD_TOOLS
    with tempfile.TemporaryDirectory(prefix="rattle-ui-android-test-") as temporary:
        work = Path(temporary)
        classes = work / "classes"
        classes.mkdir()
        sources = sorted(str(path) for path in (ANDROID / "androidTest" / "src").rglob("*.java"))
        build.run([build.jdk_tool("javac"), "-source", "8", "-target", "8", "-Xlint:-options",
                   "-classpath", str(android_jar), "-d", str(classes), *sources])
        dex = work / "dex"
        dex.mkdir()
        build.run([build.sdk_tool(tools, "d8"), "--min-api", str(build.MIN_SDK), "--lib", str(android_jar),
                   "--output", str(dex),
                   *sorted(str(path) for path in classes.rglob("*.class"))])
        base = work / "base.apk"
        manifest = work / "AndroidManifest.xml"
        manifest_text = (ANDROID / "androidTest" / "AndroidManifest.xml").read_text(encoding="utf-8")
        manifest_text = manifest_text.replace(
            'android:targetPackage="org.openrattle.ui"',
            f'android:targetPackage="{app_id}"', 1)
        manifest.write_text(manifest_text, encoding="utf-8")
        build.run([build.sdk_tool(tools, "aapt2"), "link", "-o", str(base),
                   "--manifest", str(manifest),
                   "-I", str(android_jar), "--min-sdk-version", str(build.MIN_SDK),
                   "--target-sdk-version", str(build.TARGET_SDK),
                   "--version-code", "1", "--version-name", "1.0",
                   "--no-compile-sdk-metadata"])
        unsigned = work / "unsigned.apk"
        build.assemble(base, dex / "classes.dex", unsigned)
        aligned = work / "aligned.apk"
        build.run([build.sdk_tool(tools, "zipalign"), "-f", "4", str(unsigned), str(aligned)])
        alias, keystore_type, ks_password, key_password = signing
        build.sign_apk(build.sdk_tool(tools, "apksigner"), keystore, aligned, output,
                       alias, keystore_type, ks_password, key_password)
    build.check_local_paths(output, (build.STACK, sdk, Path(keystore).parent, work))
    return output


def pick_port(adb):
    out = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=30).stdout
    used = set()
    for line in out.splitlines():
        if line.startswith("emulator-"):
            used.add(int(line.split()[0].split("-")[1]))
    for port in range(5554, 5680, 2):
        if port in used:
            continue
        sockets = []
        try:
            for number in (port, port + 1):
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sockets.append(sock)
                sock.bind(("127.0.0.1", number))
            return port
        except OSError:
            pass
        finally:
            for sock in sockets:
                sock.close()
    raise SystemExit("no free emulator console port in 5554..5678")


class Emulator:
    def __init__(self, work, build, adb, emulator, avdmanager, system_image,
                 memory_mb, cores, avd_device, existing_avd=None):
        self.work = work
        self.build = build
        self.adb = adb
        self.emulator = emulator
        self.avdmanager = avdmanager
        self.system_image = system_image
        self.memory_mb = memory_mb
        self.cores = cores
        self.avd_device = avd_device
        self.avd_home = None
        self.existing_avd = existing_avd
        self.serial = None
        self.process = None
        self.log_data = bytearray()
        self.log_lock = threading.Lock()
        self.log_thread = None

    def create_avd(self):
        if self.existing_avd:
            self.name = self.existing_avd
            return
        self.avd_home = self.work / "avd"
        self.avd_home.mkdir()
        self.name = "rattle-ui-test"
        env = os.environ.copy()
        env.update(self.env_for_sdk())
        env["ANDROID_AVD_HOME"] = str(self.avd_home)
        command = [self.avdmanager, "create", "avd", "--force", "--name", self.name,
                   "--package", self.system_image, "--device", self.avd_device]
        result = self.build.run(command, input="no\n", capture_output=True, text=True,
                                env=env, timeout=120, check=False)
        if result.returncode != 0:
            raise RuntimeError("avdmanager create avd failed:\n" + result.stdout + result.stderr)
        config = self.avd_home / (self.name + ".avd") / "config.ini"
        lines = config.read_text(encoding="utf-8").splitlines()
        replacements = {
            "disk.dataPartition.size": "1024M",
            "hw.ramSize": f"{self.memory_mb}M",
            "hw.cpu.ncore": str(self.cores),
        }
        updated = []
        present = set()
        for line in lines:
            key = line.split("=", 1)[0].strip() if "=" in line else ""
            if key in replacements:
                updated.append(f"{key}={replacements[key]}")
                present.add(key)
            else:
                updated.append(line)
        for key, value in replacements.items():
            if key not in present:
                updated.append(f"{key}={value}")
        config.write_text("\n".join(updated) + "\n", encoding="utf-8")

    def env_for_sdk(self):
        sdk = self.build.sdk_root()
        return {
            "ANDROID_HOME": str(sdk),
            "ANDROID_SDK_ROOT": str(sdk),
            "PATH": os.pathsep.join([str(sdk / "platform-tools"), str(sdk / "emulator"),
                                     str(sdk / "cmdline-tools/latest/bin"),
                                     os.environ.get("PATH", "")]),
        }

    def start(self):
        self.create_avd()
        port = pick_port(self.adb)
        self.serial = f"emulator-{port}"
        env = os.environ.copy()
        env.update(self.env_for_sdk())
        if self.avd_home is not None:
            env["ANDROID_AVD_HOME"] = str(self.avd_home)
        command = [self.emulator, "-avd", self.name, "-port", str(port),
                   "-no-window", "-no-audio", "-no-boot-anim", "-no-snapshot",
                   "-gpu", "swiftshader_indirect", "-no-metrics",
                   "-memory", str(self.memory_mb), "-cores", str(self.cores)]
        self.process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        env=env, cwd=self.work)
        self.log_thread = threading.Thread(target=self.capture_log, daemon=True)
        self.log_thread.start()
        self.adb_run("wait-for-device", timeout=90)
        deadline = time.time() + 180
        while time.time() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("emulator exited with " + str(self.process.returncode))
            result = self.adb_run("shell", "getprop", "sys.boot_completed",
                                  check=False, timeout=20)
            if result.returncode == 0 and result.stdout.strip() == "1":
                break
            time.sleep(2)
        else:
            raise RuntimeError("emulator did not finish booting in 180 seconds")
        self.adb_run("shell", "settings", "put", "global", "hide_error_dialogs", "1", check=False)
        self.adb_run("shell", "input", "keyevent", "224", check=False)
        self.adb_run("shell", "wm", "dismiss-keyguard", check=False)
        self.adb_run("shell", "input", "keyevent", "82", check=False)
        deadline = time.time() + 120
        focus = ""
        while time.time() < deadline:
            result = self.adb_run(
                "shell", "dumpsys window | grep -E 'mCurrentFocus|mDreamingLockscreen' | head -4",
                check=False, timeout=30)
            focus = " ".join(result.stdout.split())
            if "Not Responding" in focus or "responding" in focus:
                self.adb_run("shell", "input", "keyevent", "4", check=False)
                time.sleep(2)
                continue
            if ("mCurrentFocus=Window" in focus
                    and "FallbackHome" not in focus
                    and "mDreamingLockscreen=false" in focus):
                break
            time.sleep(2)
        else:
            raise RuntimeError("launcher did not get window focus: " + focus)
        time.sleep(0.5)

    def adb_run(self, *args, check=True, timeout=180, binary=False):
        command = [self.adb, "-s", self.serial, *args]
        result = subprocess.run(command, capture_output=True, text=not binary, timeout=timeout)
        if check and result.returncode != 0:
            output = result.stderr if binary else result.stdout + result.stderr
            raise RuntimeError(f"{' '.join(command)} failed ({result.returncode}):\n{output}")
        return result

    def capture_log(self):
        if not self.process or not self.process.stdout:
            return
        try:
            while True:
                chunk = self.process.stdout.read1(8192)
                if not chunk:
                    break
                with self.log_lock:
                    self.log_data.extend(chunk)
                    if len(self.log_data) > 65536:
                        del self.log_data[:-65536]
        finally:
            self.process.stdout.close()

    def log_tail(self, size=4000):
        with self.log_lock:
            data = bytes(self.log_data)
            return data[-size:].decode("utf-8", "replace")

    def stop(self):
        if self.serial:
            try:
                self.adb_run("emu", "kill", check=False, timeout=20)
            except Exception:
                pass
        if self.process and self.process.poll() is None:
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
        if self.log_thread:
            self.log_thread.join(timeout=5)
            if self.log_thread.is_alive() and self.process and self.process.stdout:
                self.process.stdout.close()
                self.log_thread.join(timeout=5)


def instrument(emulator, mode, app_id):
    emulator.adb_run("logcat", "-c", check=False, timeout=30)
    result = subprocess.run(
        [emulator.adb, "-s", emulator.serial, "shell", "am", "instrument", "-w",
         "-e", "mode", mode, "-e", "app_package", app_id, TEST_RUNNER],
        capture_output=True, text=True, timeout=180)
    output = result.stdout + result.stderr
    if result.returncode != 0 or ("PASS " + mode) not in output or ("FAIL " + mode) in output:
        logcat = emulator.adb_run("logcat", "-d", "-s", "RattleUiTest:V",
                                  check=False, timeout=30).stdout
        raise RuntimeError(
            f"instrumentation {mode} failed (exit {result.returncode}):\n{output}\n"
            f"logcat:\n{logcat[-6000:]}\nboot log:\n{emulator.log_tail()}")
    for line in output.splitlines():
        if ("PASS " + mode) in line or "INSTRUMENTATION_CODE" in line:
            print(line.strip(), flush=True)
    return output


def sleb(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        done = (value == 0 and not (byte & 0x40)) or (value == -1 and bool(byte & 0x40))
        out.append(byte if done else byte | 0x80)
        if done:
            return bytes(out)


def wasm_name(value):
    encoded = value.encode("utf-8")
    return number(len(encoded)) + encoded


# The browser compiler is not available; this valid no-op module exercises the host ABI.
def wasm_test_program():
    frame = b'["p",{"id":"apk-test"},["APK ready"]]'
    types = (number(4) + bytes((0x60, 0, 1, 0x7F))
             + bytes((0x60, 1, 0x7F, 1, 0x7F))
             + bytes((0x60, 0, 1, 0x7F))
             + bytes((0x60, 0, 0)))
    functions = number(4) + bytes((0, 1, 2, 3))
    memory = number(1) + bytes((0, 1))
    exports = number(5)
    for name, kind, index in (
        ("memory", 2, 0), ("ui_start", 0, 0), ("ui_bytes", 0, 1),
        ("ui_event", 0, 2), ("ui_stop", 0, 3),
    ):
        exports += wasm_name(name) + bytes([kind]) + number(index)

    def body(instructions):
        content = number(0) + instructions + bytes([0x0B])
        return number(len(content)) + content

    code = (number(4) + body(bytes([0x41]) + sleb(len(frame)))
            + body(bytes([0x41]) + sleb(1024))
            + body(bytes([0x41, 0]))
            + body(b""))
    data = (number(1) + bytes([0]) + bytes([0x41]) + sleb(1024) + bytes([0x0B])
            + number(len(frame)) + frame)
    return (bytes([0, 0x61, 0x73, 0x6D, 1, 0, 0, 0])
            + wasm_section(1, types) + wasm_section(3, functions)
            + wasm_section(5, memory) + wasm_section(7, exports)
            + wasm_section(10, code) + wasm_section(11, data))


def test_icon():
    spec = importlib.util.spec_from_file_location(
        "rattle_app_package", HERE.parent / "app" / "package.py")
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    return package.png(128)


def expect_refusal(action, *args):
    try:
        action(*args)
    except SystemExit:
        return
    raise AssertionError(f"{action.__name__} accepted {args!r}")


def self_test(build):
    magic = bytes([0, 0x61, 0x73, 0x6D, 1, 0, 0, 0])
    assert wasm_test_program().startswith(magic)
    assert odd().startswith(magic)
    assert len(test_icon()) > 24

    valid = build.android_manifest("Rattle & APK Test", "org.example.my_app")
    assert 'package="org.example.my_app"' in valid
    assert 'android:label="Shop/Android"' in build.android_manifest("Shop/Android", "org.example.shop")
    longest_id = "a." + "a" * 153
    assert f'package="{longest_id}"' in build.android_manifest("Rattle", longest_id)
    invalid_ids = ("shop", "com.1shop", "com.Example", "com.my-shop",
                   "com..shop", "com.shop.", "a." + "a" * 154)
    for app_id in invalid_ids:
        expect_refusal(build.android_manifest, "Rattle", app_id)
    for name in ("@string/label", "?attr/label", "bad\x7fname", "bad\x85name"):
        expect_refusal(build.android_manifest, name, "org.example.test")
    assert build.android_version_code("1.4.2") == 1_004_003
    for version in ("", "1.2.3.4", "01.2", "1.2.1000"):
        expect_refusal(build.android_version_code, version)

    for values in (("", "STORE", "KEY"), (None, "STORE", "KEY"),
                   ("alias", "", "KEY"), ("alias", "STORE", "")):
        expect_refusal(build.signing_values, "release.p12", *values, "PKCS12")
    assert build.signing_values(None, None, None, None, "PKCS12")[0] == build.DEBUG_ALIAS

    with tempfile.TemporaryDirectory(prefix="rattle-android-self-test-") as temporary:
        root = Path(temporary)
        for index, name in enumerate((".DS_Store", "probe" + chr(127) + ".txt")):
            source = root / f"source-{index}"
            source.mkdir()
            (source / name).write_text("bad", encoding="utf-8")
            expect_refusal(build.copy_resources, source, root / "assets", root / "out")

        source = root / "resources"
        source.mkdir()
        (source / "probe.txt").write_text("ok", encoding="utf-8")
        build.copy_resources(source, root / "assets", root / "out")
        assert (root / "assets" / "probe.txt").read_text(encoding="utf-8") == "ok"

        archive = root / "paths.apk"
        short_app = Path("C:/app") if os.name == "nt" else Path("/app")
        short_ui = Path("C:/ui") if os.name == "nt" else Path("/ui")
        with zipfile.ZipFile(archive, "w") as apk:
            apk.writestr("assets/index.html", "./app.wasm ./ui.js")
        build.check_local_paths(archive, (short_app, short_ui))
        with zipfile.ZipFile(archive, "w") as apk:
            apk.writestr("assets/index.html", str(short_app) + "/Resources/probe.txt")
        expect_refusal(build.check_local_paths, archive, (short_app,))

        first = root / "first.apk"
        second = root / "second.apk"
        first.write_bytes(b"A" * 200000)
        second.write_bytes(b"B" * 200000)
        destination = root / "published.apk"
        copy_barrier = threading.Barrier(2)
        original_copyfile = build.shutil.copyfile

        def copy_then_wait(source, target):
            copied = original_copyfile(source, target)
            if Path(source) in (first, second):
                copy_barrier.wait(timeout=10)
            return copied

        build.shutil.copyfile = copy_then_wait
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                published = list(workers.map(
                    lambda artifact: build.publish_apk(artifact, destination), (first, second)))
        finally:
            build.shutil.copyfile = original_copyfile
        assert published == [destination, destination]
        assert destination.read_bytes() in (first.read_bytes(), second.read_bytes())
        assert not list(root.glob(".published.apk.*.partial"))

    slash = chr(92)
    windows_program = "C:" + slash + "Program Files" + slash + "Android SDK" + slash + "build-tools" + slash + "apksigner.bat"
    windows_keystore = "C:" + slash + "Users" + slash + "Jane Doe" + slash + "release key.p12"
    windows_shell = "C:" + slash + "Program Files" + slash + "Windows" + slash + "System32" + slash + "cmd.exe"
    command = build.batch_command([windows_program, "--ks", windows_keystore], windows_shell)
    assert isinstance(command, str)
    assert command.startswith(f'"{windows_shell}" /d /s /c ""{windows_program}"')
    assert command.endswith(f'"{windows_keystore}""')
    assert chr(92) + chr(34) not in command

    if os.name == "nt":
        with tempfile.TemporaryDirectory(prefix="rattle batch ") as temporary:
            root = Path(temporary)
            batch = root / "capture args.cmd"
            keystore = Path("release key.p12")
            batch.write_text("@echo off\r\necho %~1\r\necho %~2\r\n", encoding="ascii")
            result = build.run(
                [batch, "--ks", keystore], cwd=root, capture_output=True)
            assert result.stdout.decode("ascii").splitlines() == [
                "--ks", str(keystore)]

    print("Android APK helper self-tests passed")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--avd", help="use an existing installed AVD by name")
    parser.add_argument("--private-avd", action="store_true",
                        help="always make a private AVD in the temporary directory")
    parser.add_argument("--system-image", default=SYSTEM_IMAGE,
                        help="Android SDK system image package for a private AVD")
    parser.add_argument("--avd-device", default="medium_phone",
                        help="hardware profile for a private AVD (default: medium_phone)")
    parser.add_argument("--memory-mb", type=int, default=2048,
                        help="emulator RAM cap in MiB (default: 2048)")
    parser.add_argument("--cores", type=int, default=2,
                        help="emulator CPU core cap (default: 2)")
    parser.add_argument("--self-test", action="store_true",
                        help="run APK packaging helper tests without an emulator")
    args = parser.parse_args(argv)
    build = load_build()
    if args.self_test:
        self_test(build)
        return
    existing_avd = args.avd
    if not existing_avd and not args.private_avd:
        avd_home = Path(os.environ.get("ANDROID_AVD_HOME", Path.home() / ".android" / "avd"))
        if (avd_home / "rattle-ui-1466.ini").is_file():
            existing_avd = "rattle-ui-1466"
    sdk = build.sdk_root()
    adb = build.sdk_tool(sdk / "platform-tools", "adb")
    emulator = build.sdk_tool(sdk / "emulator", "emulator")
    try:
        avdmanager = build.sdk_tool(sdk / "cmdline-tools" / "latest" / "bin", "avdmanager")
    except SystemExit:
        avdmanager = shutil.which("avdmanager")
    if not avdmanager:
        raise SystemExit("missing Android tool: avdmanager")
    for tool in (adb, emulator, avdmanager):
        if not tool or not Path(tool).is_file():
            raise SystemExit(f"missing Android tool: {tool}")
    if args.memory_mb < 512 or args.cores < 1:
        raise SystemExit("--memory-mb must be at least 512 and --cores must be positive")
    image_parts = args.system_image.split(";")
    if len(image_parts) != 4 or image_parts[0] != "system-images":
        raise SystemExit("--system-image must look like system-images;API;TAG;ABI")
    image_path = sdk / "system-images" / Path(*image_parts[1:])
    if not image_path.is_dir():
        raise SystemExit(f"missing Android system image {args.system_image} under {sdk}")

    with tempfile.TemporaryDirectory(prefix="rattle-ui-android-test-") as temporary:
        work = Path(temporary)
        # Disposable test-only credentials (not-a-secret). Exercise the same
        # environment-based password route a local release build uses.
        store_password = "rattle-test-store-not-a-secret"
        # PKCS12 stores created by the JDK use the store password for the key.
        key_password = store_password
        store_env = "RATTLE_ANDROID_TEST_STORE_PASSWORD"
        key_env = "RATTLE_ANDROID_TEST_KEY_PASSWORD"
        os.environ[store_env] = store_password
        os.environ[key_env] = key_password
        keystore = work / "release-test.p12"
        alias = "rattle-release-test"
        build.make_keystore(keystore, build.jdk_tool("keytool"), alias=alias,
                            store_password=store_password, key_password=key_password)
        test_signing = (alias, "PKCS12", "env:" + store_env, "env:" + key_env)
        app_program = work / "app.wasm"
        app_program.write_bytes(wasm_test_program())
        resource_dir = work / "resources"
        resource_dir.mkdir()
        (resource_dir / "probe.txt").write_text("resource from app.json", encoding="utf-8")
        icon = work / "icon.png"
        icon.write_bytes(test_icon())
        app_apk = build.build_program(
            work / "app", app_program, "Rattle & APK Test", APP_ID, "1.2.3",
            icon=icon, resources=resource_dir, keystore=keystore,
            key_alias=alias, ks_pass_env=store_env, key_pass_env=key_env)
        test_apk = build_test_apk(build, work / "test.apk", keystore, test_signing, APP_ID)
        print(f"built app APK ({app_apk.stat().st_size} bytes) and test APK", flush=True)

        emulator_driver = Emulator(work, build, adb, emulator, avdmanager,
                                   args.system_image, args.memory_mb, args.cores, args.avd_device,
                                   existing_avd=existing_avd)
        try:
            emulator_driver.start()
            print(f"booted {emulator_driver.serial} with AVD {emulator_driver.name}", flush=True)
            for package in (APP_ID, TEST_PACKAGE):
                emulator_driver.adb_run("uninstall", package, check=False, timeout=60)
            emulator_driver.adb_run("install", "-r", "-t", str(app_apk), timeout=120)
            emulator_driver.adb_run("install", "-r", "-t", str(test_apk), timeout=120)
            instrument(emulator_driver, "smoke", APP_ID)
        except Exception:
            tail = emulator_driver.log_tail()
            if tail:
                print("\n--- emulator log tail ---\n" + tail, file=sys.stderr)
            raise
        finally:
            emulator_driver.stop()
    print("Android emulator test passed")


if __name__ == "__main__":
    main(sys.argv[1:])
