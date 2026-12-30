#!/usr/bin/env python3
"""Общая логика Galaxy Colony Launcher: авторизация, Java 21, NeoForge, SHA-256 синхронизация."""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import threading
import uuid
import sys
import shlex
import zipfile
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

APP = Path.home() / ".galaxy_colony_launcher"
APP.mkdir(exist_ok=True)
TOKEN_FILE = APP / "token.json"
PROFILE_FILE = APP / "profile.json"
SETTINGS_FILE = APP / "settings.json"
CLIENT_PID_FILE = APP / "client.pid"
DEFAULT_SERVER = "https://galaxycolony.duckdns.org"
NEOFORGE_VERSION = "21.1.235"
GAME_SERVER = "arcanum.mc-join.me"
NEOFORGE_INSTALLER = ("https://maven.neoforged.net/releases/net/neoforged/neoforge/"
                      + NEOFORGE_VERSION + "/neoforge-" + NEOFORGE_VERSION + "-installer.jar")
UA = {"User-Agent": "GalaxyColonyLauncher/1.0"}
CHUNK = 1024 * 256
LAUNCHER_VERSION = "1.1.7"
RELEASES_URL = "https://api.github.com/repos/gulan4ik/galaxycolony-launcher/releases/latest"
MAC_RELEASE_URL = "https://galaxycolony.duckdns.org/downloads/GalaxyColonyLauncher-macOS-{tag}.zip"

STATE = {"status": "Готов к работе", "busy": False, "logs": [], "progress": 0, "total": 0, "ready": False}


def _version(value):
    nums = re.findall(r"\d+", value or "")
    return tuple(int(x) for x in nums[:4]) or (0,)


def _update_url(release):
    if platform.system() == "Darwin":
        return MAC_RELEASE_URL.format(tag=release.get("tag_name", "").lstrip("v"))
    wanted = "GalaxyColonyLauncher.exe" if platform.system() == "Windows" else "GalaxyColonyLauncher"
    return next((a.get("browser_download_url") for a in release.get("assets", [])
                 if a.get("name") == wanted), None)


def check_launcher_update():
    if not getattr(sys, "frozen", False):
        return False
    try:
        req = Request(RELEASES_URL, headers={**UA, "Accept": "application/vnd.github+json"})
        with urlopen(req, timeout=4) as response:
            release = json.loads(response.read().decode())
        tag = release.get("tag_name", "")
        if _version(tag) <= _version(LAUNCHER_VERSION):
            return False
        url = _update_url(release)
        if not url:
            return False
        mac = platform.system() == "Darwin"
        downloaded = APP / ("launcher-update.zip" if mac else "launcher-update.bin")
        with urlopen(Request(url, headers=UA), timeout=180) as response, downloaded.open("wb") as out:
            shutil.copyfileobj(response, out)
        current = Path(sys.executable).resolve()
        if platform.system() == "Windows":
            script = APP / "update-launcher.cmd"
            script.write_text("@echo off\n"
                "timeout /t 2 /nobreak >nul\n"
                f"move /y {shlex.quote(str(downloaded))} {shlex.quote(str(current))} >nul\n"
                f"start \"\" {shlex.quote(str(current))}\n"
                "del \"%~f0\"\n", encoding="utf-8")
            subprocess.Popen(["cmd", "/c", str(script)], creationflags=0x00000008)
        elif mac:
            old_app = current.parents[2]
            unpack = APP / "launcher-unpack"
            shutil.rmtree(unpack, ignore_errors=True)
            with zipfile.ZipFile(downloaded) as archive:
                archive.extractall(unpack)
            new_app = unpack / "GalaxyColonyLauncher.app"
            command = (f"sleep 2; rm -rf {shlex.quote(str(old_app))}; "
                       f"mv {shlex.quote(str(new_app))} {shlex.quote(str(old_app))}; "
                       f"open {shlex.quote(str(old_app))}")
            subprocess.Popen(["/bin/sh", "-c", command], start_new_session=True)
        else:
            os.replace(downloaded, current)
            current.chmod(current.stat().st_mode | 0o111)
            os.execv(str(current), [str(current), *sys.argv[1:]])
        os._exit(0)
    except Exception as exc:
        print("[Launcher] Проверка обновления пропущена:", exc, flush=True)
    return False


def log(msg: str):
    STATE["logs"].append(msg)
    STATE["logs"] = STATE["logs"][-120:]
    print("[Launcher]", msg, flush=True)


def set_status(text: str, busy: bool | None = None, ready: bool | None = None):
    STATE["status"] = text
    if busy is not None:
        STATE["busy"] = busy
    if ready is not None:
        STATE["ready"] = ready


def mc_home() -> Path:
    sysname = platform.system()
    if sysname == "Darwin":
        return Path.home() / "Library/Application Support/minecraft"
    if sysname == "Windows":
        return Path(os.environ.get("APPDATA", str(Path.home() / "AppData/Roaming"))) / ".minecraft"
    return Path.home() / ".minecraft"


def system_ram_gb() -> int:
    try:
        if platform.system() == "Darwin":
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True)
            return max(1, int(out.strip()) // (1024 ** 3))
        if platform.system() == "Windows":
            import ctypes
            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("memory_load", ctypes.c_ulong),
                            ("total", ctypes.c_ulonglong), ("avail", ctypes.c_ulonglong),
                            ("page_total", ctypes.c_ulonglong), ("page_avail", ctypes.c_ulonglong),
                            ("virt_total", ctypes.c_ulonglong), ("virt_avail", ctypes.c_ulonglong),
                            ("ext", ctypes.c_ulonglong)]
            status = MemoryStatus(); status.length = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return max(1, int(status.total) // (1024 ** 3))
        return max(1, int(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / (1024 ** 3)))
    except Exception:
        return 8


def max_ram_gb() -> int:
    total = system_ram_gb()
    return max(2, min(total - 2, int(total * 0.75)))


def configured_ram_gb() -> int:
    try:
        value = int(json.loads(SETTINGS_FILE.read_text()).get("ram_gb", 4))
    except Exception:
        value = 4
    return max(2, min(max_ram_gb(), value))


def save_ram_gb(value: int):
    SETTINGS_FILE.write_text(json.dumps({"ram_gb": max(2, min(max_ram_gb(), int(value)))}))


def client_running() -> bool:
    try:
        pid = int(CLIENT_PID_FILE.read_text())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError, FileNotFoundError):
        CLIENT_PID_FILE.unlink(missing_ok=True)
        return False


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def api(base: str, path: str, method: str = "GET", body: dict | None = None, token: str = "") -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json", **UA}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(base.rstrip("/") + path, data=data, headers=headers, method=method)
    with urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def java_ok(java_bin: str) -> bool:
    try:
        out = subprocess.check_output([java_bin, "-version"], stderr=subprocess.STDOUT, text=True, timeout=10)
        m = re.search(r'version "(\d+)', out)
        return bool(m) and int(m.group(1)) >= 21
    except Exception:
        return False


def find_java() -> str:
    jre = APP / "jre/bin/java.exe" if platform.system() == "Windows" else APP / "jre/bin/java"
    if jre.exists() and java_ok(str(jre)):
        return str(jre)
    system = shutil.which("java")
    if system and java_ok(system):
        return system
    return ""


def install_java() -> str:
    os_name = {"Windows": "windows", "Linux": "linux", "Darwin": "mac"}.get(platform.system(), "linux")
    arch = {"x86_64": "x64", "AMD64": "x64", "arm64": "aarch64", "aarch64": "aarch64"}.get(
        platform.machine(), "x64")
    url = ("https://api.adoptium.net/v3/binary/latest/21/ga/" + os_name + "/" + arch
           + "/jre/hotspot/normal/eclipse")
    dest = APP / ("jre.zip" if os_name == "windows" else "jre.tar.gz")
    log(f"Скачиваю Java 21 ({os_name}/{arch})...")
    with urlopen(Request(url, headers=UA), timeout=180) as r, dest.open("wb") as f:
        shutil.copyfileobj(r, f)
    target = APP / "jre"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir()
    if os_name == "windows":
        import zipfile
        with zipfile.ZipFile(dest) as z:
            z.extractall(target)
    else:
        with tarfile.open(dest) as tf:
            tf.extractall(target)
    exe = "java.exe" if os_name == "windows" else "java"
    found = next((p for p in target.rglob("bin/" + exe) if p.is_file()), None)
    if not found:
        raise RuntimeError("В распакованном JRE не найден " + exe)
    bindir = target / "bin"
    bindir.mkdir(exist_ok=True)
    link = bindir / exe
    if found.resolve() != link.resolve():
        link.symlink_to(found.resolve())
    dest.unlink(missing_ok=True)
    log("Java 21 установлена")
    return str(link)


def neoforge_profile_path() -> Path:
    return mc_home() / "versions" / ("neoforge-" + NEOFORGE_VERSION) / ("neoforge-" + NEOFORGE_VERSION + ".json")


def ensure_neoforge(java_bin: str):
    prof = neoforge_profile_path()
    client_jar = prof.parent / ("neoforge-" + NEOFORGE_VERSION + "-client.jar")
    lib_jar = (mc_home() / "libraries" / "net" / "neoforged" / "neoforge" / NEOFORGE_VERSION
               / ("neoforge-" + NEOFORGE_VERSION + "-client.jar"))
    if prof.exists() and (client_jar.exists() or lib_jar.exists()):
        log("Профиль NeoForge " + NEOFORGE_VERSION + " уже установлен")
        return
    installer = APP / ("neoforge-" + NEOFORGE_VERSION + "-installer.jar")
    if not installer.exists():
        log("Скачиваю установщик NeoForge " + NEOFORGE_VERSION + "...")
        with urlopen(Request(NEOFORGE_INSTALLER, headers=UA), timeout=180) as r, installer.open("wb") as f:
            shutil.copyfileobj(r, f)
    log("Устанавливаю профиль NeoForge (библиотеки и ассеты скачаются автоматически)...")
    res = subprocess.run([java_bin, "-jar", str(installer), "--installClient", str(mc_home())],
                         capture_output=True, text=True, timeout=900)
    if res.returncode != 0 or not prof.exists():
        raise RuntimeError("Установка NeoForge завершилась с кодом " + str(res.returncode)
                           + ": " + (res.stdout + res.stderr)[-400:])
    log("Профиль NeoForge " + NEOFORGE_VERSION + " установлен")


def offline_uuid(name: str) -> str:
    """Стандартный offline-UUID Minecraft: MD5('OfflinePlayer:' + name) с v3-битами."""
    h = bytearray(hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest())
    h[6] = (h[6] & 0x0f) | 0x30
    h[8] = (h[8] & 0x3f) | 0x80
    return str(uuid.UUID(bytes=bytes(h)))


def _os_name() -> str:
    return {"Darwin": "osx", "Windows": "windows"}.get(platform.system(), "linux")


def _arch() -> str:
    m = platform.machine().lower()
    return "x86" if m in ("i386", "i686", "x86") else "x64"


def _allowed(entry) -> bool:
    if isinstance(entry, str):
        return True
    rules = entry.get("rules", [])
    if not rules:
        return True
    ok = False
    for r in rules:
        act = r.get("action", "allow")
        cond = r.get("os", {})
        match = True
        if "name" in cond and cond["name"] != _os_name():
            match = False
        if "arch" in cond and cond["arch"] != _arch():
            match = False
        if any(r.get("features", {}).values()):
            match = False
        if match:
            ok = (act == "allow")
    return ok


def _flatten(args):
    out = []
    for a in args:
        if not _allowed(a):
            continue
        v = a["value"] if isinstance(a, dict) else a
        if isinstance(v, list):
            out.extend(_flatten(v))
        elif isinstance(v, str):
            out.append(v)
    return out


def build_launch_command(java_bin: str, username: str, mc_uuid: str, access_token: str,
                         ram_gb: int = 4) -> list[str]:
    """Собрать команду прямого запуска NeoForge 21.1.235 с данными аккаунта сайта."""
    mc = mc_home()
    neo = json.loads(neoforge_profile_path().read_text())
    parent_path = mc / "versions" / neo.get("inheritsFrom", "1.21.1") / (neo.get("inheritsFrom", "1.21.1") + ".json")
    parent = json.loads(parent_path.read_text()) if parent_path.exists() else {}
    sep = ";" if platform.system() == "Windows" else ":"

    libs = []
    seen = set()
    for prof in (parent, neo):
        for lib in prof.get("libraries", []):
            art = lib.get("downloads", {}).get("artifact", {})
            rel = art.get("path")
            if not rel:
                continue
            p = mc / "libraries" / rel
            if p.exists() and str(p) not in seen:
                seen.add(str(p))
                libs.append(str(p))
    client = mc / "libraries" / "net" / "neoforged" / "neoforge" / NEOFORGE_VERSION / (
        "neoforge-" + NEOFORGE_VERSION + "-client.jar")
    if not client.exists():
        client = neoforge_profile_path().parent / ("neoforge-" + NEOFORGE_VERSION + "-client.jar")
    # Модуль neoforge подхватывается ModLauncher из neoforge-21.1.235-universal.jar
    # (PathBasedLocator), а minecraft — из ванильного client-1.21.1...jar;
    # патченный client.jar добавлять в classpath не нужно (даёт split-package).
    natives = mc / "bin" / ("natives-" + _os_name())
    natives.mkdir(parents=True, exist_ok=True)

    variables = {
        "${auth_player_name}": username,
        "${auth_uuid}": mc_uuid,
        "${auth_access_token}": access_token,
        "${user_type}": "legacy",
        "${version_type}": "release",
        "${version_name}": "neoforge-" + NEOFORGE_VERSION,
        "${game_directory}": str(mc),
        "${assets_root}": str(mc / "assets"),
        "${assets_index_name}": str(parent.get("assets", "17")),
        "${clientid}": "galaxycolony",
        "${auth_xuid}": "",
        "${user_properties}": "{}",
        "${resolution_width}": "1280",
        "${resolution_height}": "720",
        "${library_directory}": str(mc / "libraries"),
        "${classpath_separator}": sep,
        "${classpath}": sep.join(libs),
        "${natives_directory}": str(natives),
        "${launcher_name}": "GalaxyColonyLauncher",
        "${launcher_version}": "1.0",
    }

    def subst(items):
        out = []
        for s in _flatten(items):
            for k, v in variables.items():
                s = s.replace(k, v)
            if s and "${" not in s and not s.startswith("--quickPlay"):
                out.append(s)
        return out

    jvm = (["-Xms2G", "-Xmx" + str(ram_gb) + "G",
            "-Dgalaxy.launcher.token=" + access_token,
            "-Dgalaxy.launcher.name=" + username,
            "-Dgalaxy.launcher.uuid=" + mc_uuid]
           + subst(parent.get("arguments", {}).get("jvm", []))
           + subst(neo.get("arguments", {}).get("jvm", [])))
    game = subst(parent.get("arguments", {}).get("game", [])) + subst(neo.get("arguments", {}).get("game", []))
    # убираем quickPlay-аргументы без значений (могут сломать запуск)
    game = [g for g in game if not g.startswith("--quickPlay") and g != "--xuid"]
    # Единственная точка входа в мультиплеер — сервер Galaxy Colony.
    game += ["--quickPlayMultiplayer", GAME_SERVER]
    main_class = neo.get("mainClass") or parent.get("mainClass") or "net.minecraft.client.main.Main"
    return [java_bin] + jvm + [main_class] + game


def launch_client(username: str, mc_uuid: str, access_token: str, ram_gb: int = 4):
    if client_running():
        raise RuntimeError("Клиент уже запущен")
    java = find_java() or install_java()
    cmd = build_launch_command(java, username, mc_uuid, access_token, ram_gb)
    logfile = APP / "client.log"
    logfile.write_text(" ".join(cmd[:6]) + " ... [cmd length=" + str(len(cmd)) + "]\n")
    with logfile.open("a") as f:
        proc = subprocess.Popen(cmd, cwd=str(mc_home()), stdout=f, stderr=subprocess.STDOUT)
    CLIENT_PID_FILE.write_text(str(proc.pid))
    def clear_pid():
        proc.wait()
        CLIENT_PID_FILE.unlink(missing_ok=True)
    threading.Thread(target=clear_pid, daemon=True).start()
    log("Клиент запущен (PID " + str(proc.pid) + ") под аккаунтом " + username
        + " | лог: " + str(logfile))
    return proc.pid


class LauncherState:
    def __init__(self):
        self.base = DEFAULT_SERVER
        self.token = ""
        self.profile = {}
        self.java_ready = False
        self.neoforge_ready = False
        if TOKEN_FILE.exists():
            saved = json.loads(TOKEN_FILE.read_text())
            self.token = saved.get("token", "")
        if PROFILE_FILE.exists() and self.token:
            self.profile = json.loads(PROFILE_FILE.read_text())
        elif not self.token:
            PROFILE_FILE.unlink(missing_ok=True)

    def save_token(self, res: dict, username: str, mc_name: str,
                   remember: bool = True, password: str = ""):
        self.token = res["token"]
        mc = res.get("minecraft_name", mc_name) or username
        self.profile.update({"username": res.get("username", username),
                             "minecraft_name": mc,
                             "uuid": res.get("uuid", offline_uuid(mc)),
                             "access_token": res.get("access_token", self.token),
                             "signed_token": res.get("signed_token", "")})
        if remember:
            self.profile["password"] = password
            TOKEN_FILE.write_text(json.dumps({"server": self.base, "token": self.token}))
            PROFILE_FILE.write_text(json.dumps(self.profile, indent=2))
            try:
                TOKEN_FILE.chmod(0o600)
                PROFILE_FILE.chmod(0o600)
            except OSError:
                pass
        else:
            self.profile.pop("password", None)
            TOKEN_FILE.unlink(missing_ok=True)
            PROFILE_FILE.unlink(missing_ok=True)
        log("Авторизация успешна: " + self.profile["username"])

    def info(self) -> dict:
        user = self.profile.get("username", "")
        # Called by the 250 ms UI timer; never perform network requests here.
        return {**STATE, "base": self.base,
                "logged_in": bool(self.token and self.profile.get("password")),
                 "username": user, "minecraft_name": self.profile.get("minecraft_name", ""),
                 "uuid": self.profile.get("uuid", ""),
                 "access_token": self.profile.get("access_token", self.token),
                 "signed_token": self.profile.get("signed_token", ""),
                  "mc_home": "", "java": self.java_ready,
                  "neoforge": self.neoforge_ready}

    def refresh_signed_token(self):
        if not self.token:
            raise RuntimeError("Выполните вход в лаунчер")
        res = api(self.base, "/api/me", token=self.token)
        signed = res.get("signed_token", "")
        if not signed:
            raise RuntimeError("Сервер не выдал токен лаунчера")
        self.profile.update({
            "username": res.get("username", self.profile.get("username", "")),
            "minecraft_name": res.get("minecraft_name", self.profile.get("minecraft_name", "")),
            "uuid": res.get("uuid", self.profile.get("uuid", "")),
            "signed_token": signed,
        })
        PROFILE_FILE.write_text(json.dumps(self.profile, indent=2))
        return signed

    def _download(self, entry: dict):
        rel = entry["path"]
        dest = mc_home() / rel
        if dest.exists() and dest.stat().st_size == entry["size"] and sha256_file(dest) == entry["sha256"]:
            return "skip"
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        req = Request(self.base + "/api/files/" + quote(rel), headers={"Authorization": "Bearer " + self.token, **UA})
        h = hashlib.sha256()
        with urlopen(req, timeout=120) as r, tmp.open("wb") as f:
            while True:
                b = r.read(CHUNK)
                if not b:
                    break
                f.write(b)
                h.update(b)
        if h.hexdigest() != entry["sha256"]:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("SHA-256 не совпал: " + rel)
        tmp.replace(dest)
        return "ok"

    def sync(self):
        if not self.token or not self.profile.get("password"):
            set_status("Введите пароль и выполните вход", busy=False, ready=False)
            return {"ok": False, "error": "Введите пароль и выполните вход"}

        def job():
            try:
                set_status("Проверяю Java, NeoForge и файлы...", busy=True, ready=False)
                manifest = api(self.base, "/api/manifest", token=self.token)
                files = manifest["files"]
                STATE["progress"] = 0
                STATE["total"] = len(files)
                java = find_java() or install_java()
                ensure_neoforge(java)
                self.java_ready = True
                self.neoforge_ready = True
                todo = [e for e in files
                        if not (mc_home() / e["path"]).exists()
                        or (mc_home() / e["path"]).stat().st_size != e["size"]
                        or sha256_file(mc_home() / e["path"]) != e["sha256"]]
                log(f"Файлов: {len(files)}, требует скачивания: {len(todo)}")
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                    for fut in concurrent.futures.as_completed([ex.submit(self._download, e) for e in todo]):
                        fut.result()
                        STATE["progress"] += 1
                bad = [e["path"] for e in files
                       if not (mc_home() / e["path"]).exists()
                       or sha256_file(mc_home() / e["path"]) != e["sha256"]]
                if bad:
                    set_status("ОШИБКА: битые файлы: " + ", ".join(bad[:3]), busy=False, ready=False)
                    return
                set_status(f"Всё готово: Java 21, NeoForge {NEOFORGE_VERSION}, {len(files)} файлов проверены (SHA-256)",
                           busy=False, ready=True)
            except Exception as e:
                if getattr(e, "code", None) == 401:
                    self.token = ""
                    TOKEN_FILE.unlink(missing_ok=True)
                    set_status("Сессия истекла — войди заново", busy=False, ready=False)
                    return
                log("Ошибка: " + str(e))
                set_status("Ошибка синхронизации: " + str(e), busy=False, ready=False)

        threading.Thread(target=job, daemon=True).start()
        return {"ok": True}
