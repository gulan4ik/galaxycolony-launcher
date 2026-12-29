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
import time
import uuid
import sys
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
# Оконный exe без консоли: дочерние консольные процессы (java.exe) нужно запускать
# без собственного окна консоли, иначе Windows открывает отдельное чёрное окно.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_JAVA_CACHE = {"time": -1e9, "path": ""}
_JAVA_CACHE_TTL = 15.0

STATE = {"status": "Готов к работе", "busy": False, "logs": [], "progress": 0, "total": 0, "ready": False}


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
    except (OSError, ValueError):
        CLIENT_PID_FILE.unlink(missing_ok=True)
        return False
    if os.name == "nt":
        # os.kill(pid, 0) на Windows убивает процесс (TerminateProcess),
        # поэтому проверяем его через OpenProcess/GetExitCodeProcess.
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            CLIENT_PID_FILE.unlink(missing_ok=True)
            return False
        try:
            code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            if ok and code.value == 259:  # STILL_ACTIVE
                return True
        finally:
            kernel32.CloseHandle(handle)
        CLIENT_PID_FILE.unlink(missing_ok=True)
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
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
        out = subprocess.check_output([java_bin, "-version"], stderr=subprocess.STDOUT, text=True,
                                      timeout=10, creationflags=NO_WINDOW)
        m = re.search(r'version "(\d+)', out)
        return bool(m) and int(m.group(1)) >= 21
    except Exception:
        return False


def _bundled_java() -> str:
    jre = APP / "jre"
    exe = "java.exe" if platform.system() == "Windows" else "java"
    candidates = [jre / "bin" / exe]
    if jre.exists():
        candidates += [p for p in jre.rglob(exe) if p.parent.name == "bin"]
    for c in candidates:
        if c.is_file() and java_ok(str(c)):
            return str(c)
    return ""


def find_java(force: bool = False) -> str:
    now = time.monotonic()
    if not force and now - _JAVA_CACHE["time"] < _JAVA_CACHE_TTL:
        return _JAVA_CACHE["path"]
    bundled = _bundled_java()
    if bundled:
        path = bundled
    else:
        system = shutil.which("java")
        path = system if system and java_ok(system) else ""
    _JAVA_CACHE["time"] = now
    _JAVA_CACHE["path"] = path
    return path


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
    found = next((p for p in target.rglob(exe) if p.parent.name == "bin" and p.is_file()), None)
    if not found:
        raise RuntimeError("В распакованном JRE не найден " + exe)
    if platform.system() == "Windows":
        # symlink на Windows требует прав администратора/режима разработчика,
        # поэтому используем java.exe из распакованной папки напрямую.
        dest.unlink(missing_ok=True)
        _JAVA_CACHE.update(time=time.monotonic(), path=str(found))
        log("Java 21 установлена")
        return str(found)
    bindir = target / "bin"
    bindir.mkdir(exist_ok=True)
    link = bindir / exe
    if found.resolve() != link.resolve():
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(found.resolve())
    dest.unlink(missing_ok=True)
    _JAVA_CACHE.update(time=time.monotonic(), path=str(link))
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
                         capture_output=True, text=True, timeout=900, creationflags=NO_WINDOW)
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


def _unsupported_graphics_mod(path: str) -> bool:
    """Iris/Sodium versions in the old pack break GeckoLib rendering."""
    normalized = path.replace("\\", "/").lower()
    name = Path(normalized).name
    return (
        "/mods/" in "/" + normalized
        and name.endswith(".jar")
        and name.startswith(("iris-", "sodium-"))
    )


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


LIBRARY_URL = "https://libraries.minecraft.net/"
ASSET_URL = "https://resources.download.minecraft.net/"


def _parent_profile() -> dict:
    mc = mc_home()
    neo = json.loads(neoforge_profile_path().read_text())
    parent_id = neo.get("inheritsFrom", "1.21.1")
    parent_path = mc / "versions" / parent_id / (parent_id + ".json")
    return json.loads(parent_path.read_text()) if parent_path.exists() else {}


def ensure_assets():
    """Скачать индекс ресурсов ванильного Minecraft и недостающие объекты (звуки, текстуры, иконки)."""
    if not neoforge_profile_path().exists():
        return
    parent = _parent_profile()
    meta = parent.get("assetIndex") or {}
    idx_id = str(meta.get("id") or parent.get("assets") or "17")
    assets = mc_home() / "assets"
    idx_dir = assets / "indexes"
    idx_dir.mkdir(parents=True, exist_ok=True)
    idx_path = idx_dir / (idx_id + ".json")
    need_index = not idx_path.exists()
    if not need_index and meta.get("sha1"):
        need_index = hashlib.sha1(idx_path.read_bytes()).hexdigest() != meta["sha1"]
    if need_index:
        url = meta.get("url") or ("https://piston-meta.mojang.com/mc/assets/" + idx_id + "/" + idx_id + ".json")
        log("Скачиваю индекс ресурсов Minecraft " + idx_id + "...")
        with urlopen(Request(url, headers=UA), timeout=120) as r:
            idx_path.write_bytes(r.read())
    index = json.loads(idx_path.read_text(encoding="utf-8"))
    objects = index.get("objects", {})
    obj_dir = assets / "objects"
    todo = []
    for o in objects.values():
        h = o.get("hash", "")
        if h and not (obj_dir / h[:2] / h).is_file():
            todo.append(h)
    todo = list(dict.fromkeys(todo))
    if not todo:
        return
    log(f"Докачиваю ресурсы Minecraft: {len(todo)} из {len(objects)}...")
    STATE["progress"] = 0
    STATE["total"] = len(todo)

    def fetch(h):
        dest = obj_dir / h[:2] / h
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".part")
        with urlopen(Request(ASSET_URL + h[:2] + "/" + h, headers=UA), timeout=120) as r, tmp.open("wb") as f:
            shutil.copyfileobj(r, f)
        tmp.replace(dest)
        STATE["progress"] += 1

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(fetch, h) for h in todo]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()
    log("Ресурсы Minecraft загружены")


def _profile_libraries() -> list[tuple[str, str]]:
    """(относительный путь, url) библиотек профилей NeoForge и ванильного Minecraft для текущей ОС."""
    neo = json.loads(neoforge_profile_path().read_text())
    parent = _parent_profile()
    out, seen = [], set()
    for prof in (parent, neo):
        for lib in prof.get("libraries", []):
            if not _allowed(lib):
                continue
            art = lib.get("downloads", {}).get("artifact", {})
            rel = art.get("path")
            if not rel or rel in seen:
                continue
            seen.add(rel)
            out.append((rel, art.get("url") or (LIBRARY_URL + rel)))
    return out


def ensure_libraries():
    """Докачать отсутствующие библиотеки Minecraft/NeoForge (netty, authlib, lwjgl и т.д.)."""
    if not neoforge_profile_path().exists():
        return
    base = mc_home() / "libraries"
    missing = [(rel, url) for rel, url in _profile_libraries() if not (base / rel).is_file()]
    if not missing:
        return
    log(f"Докачиваю библиотеки Minecraft/NeoForge: {len(missing)} шт.")
    for rel, url in missing:
        dest = base / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        with urlopen(Request(url, headers=UA), timeout=120) as r, tmp.open("wb") as f:
            shutil.copyfileobj(r, f)
        tmp.replace(dest)
    log("Библиотеки загружены")


def disable_extra_mods(files: list[dict]):
    """Перенести в mods_disabled/ jar-моды, которых нет в манифесте лаунчера."""
    mods_dir = mc_home() / "mods"
    if not mods_dir.is_dir():
        return
    expected = {str(e.get("path", "")).replace("\\", "/") for e in files}
    backup_dir = mc_home() / "mods_disabled"
    moved = []
    for p in sorted(mods_dir.glob("*.jar")):
        if ("mods/" + p.name) in expected:
            continue
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / p.name
        if target.exists():
            target.unlink()
        p.replace(target)
        moved.append(p.name)
    if moved:
        log(f"Отключены лишние моды ({len(moved)}): " + ", ".join(moved[:8])
            + (" ..." if len(moved) > 8 else "") + f" (перенесены в {backup_dir})")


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
    missing = []
    for prof in (parent, neo):
        for lib in prof.get("libraries", []):
            if not _allowed(lib):
                continue
            art = lib.get("downloads", {}).get("artifact", {})
            rel = art.get("path")
            if not rel:
                continue
            p = mc / "libraries" / rel
            if p.exists():
                if str(p) not in seen:
                    seen.add(str(p))
                    libs.append(str(p))
            elif rel not in missing:
                missing.append(rel)
    if missing:
        raise RuntimeError("Не хватает библиотек (" + str(len(missing)) + "): " + ", ".join(missing[:5])
                           + ". Нажми «Проверить / докачать»")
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
    ensure_libraries()
    ensure_assets()
    cmd = build_launch_command(java, username, mc_uuid, access_token, ram_gb)
    logfile = APP / "client.log"
    logfile.write_text(" ".join(cmd[:6]) + " ... [cmd length=" + str(len(cmd)) + "]\n")
    with logfile.open("a") as f:
        proc = subprocess.Popen(cmd, cwd=str(mc_home()), stdout=f, stderr=subprocess.STDOUT,
                                creationflags=NO_WINDOW)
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
        if TOKEN_FILE.exists():
            saved = json.loads(TOKEN_FILE.read_text())
            self.token = saved.get("token", "")
        if PROFILE_FILE.exists() and self.token:
            self.profile = json.loads(PROFILE_FILE.read_text())
        elif not self.token:
            PROFILE_FILE.unlink(missing_ok=True)

    def save_token(self, res: dict, username: str, mc_name: str, remember: bool = True):
        self.token = res["token"]
        mc = res.get("minecraft_name", mc_name) or username
        self.profile.update({"username": res.get("username", username),
                             "minecraft_name": mc,
                             "uuid": res.get("uuid", offline_uuid(mc)),
                             "access_token": res.get("access_token", self.token)})
        if remember:
            TOKEN_FILE.write_text(json.dumps({"server": self.base, "token": self.token}))
            PROFILE_FILE.write_text(json.dumps(self.profile, indent=2))
        else:
            TOKEN_FILE.unlink(missing_ok=True)
            PROFILE_FILE.unlink(missing_ok=True)
        log("Авторизация успешна: " + self.profile["username"])

    def info(self) -> dict:
        """Локальное состояние для интерфейса — без сетевых запросов."""
        return {**STATE, "base": self.base, "logged_in": bool(self.token),
                "username": self.profile.get("username", ""),
                "minecraft_name": self.profile.get("minecraft_name", ""),
                "uuid": self.profile.get("uuid", ""),
                "access_token": self.profile.get("access_token") or self.token,
                "signed_token": self.profile.get("signed_token", ""),
                "mc_home": str(mc_home()), "java": find_java(),
                "neoforge": neoforge_profile_path().exists()}

    def refresh_profile(self):
        """Подтянуть профиль и signed_token с сервера (вызывать из фонового потока)."""
        if not self.token:
            return
        try:
            me = api(self.base, "/api/me", token=self.token)
        except Exception:
            return
        if not me.get("ok"):
            return
        self.profile.update({
            "username": me.get("username", self.profile.get("username", "")),
            "minecraft_name": me.get("minecraft_name", self.profile.get("minecraft_name", "")),
            "uuid": me.get("uuid", self.profile.get("uuid", "")),
        })
        if me.get("signed_token"):
            self.profile["signed_token"] = me["signed_token"]
        if TOKEN_FILE.exists():
            PROFILE_FILE.write_text(json.dumps(self.profile, indent=2))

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
        if not self.token:
            set_status("Сначала войди в аккаунт", busy=False, ready=False)
            return {"ok": False, "error": "Сначала войди или зарегистрируйся"}

        def job():
            try:
                set_status("Проверяю Java, NeoForge и файлы...", busy=True, ready=False)
                manifest = api(self.base, "/api/manifest", token=self.token)
                files = [
                    entry for entry in manifest["files"]
                    if not _unsupported_graphics_mod(entry["path"])
                ]
                # Do not leave incompatible graphics mods from older installs.
                for entry in manifest["files"]:
                    if _unsupported_graphics_mod(entry["path"]):
                        (mc_home() / entry["path"]).unlink(missing_ok=True)
                STATE["progress"] = 0
                STATE["total"] = len(files)
                java = find_java() or install_java()
                ensure_neoforge(java)
                ensure_libraries()
                ensure_assets()
                disable_extra_mods(files)
                todo = [e for e in files
                        if not (mc_home() / e["path"]).exists()
                        or (mc_home() / e["path"]).stat().st_size != e["size"]
                        or sha256_file(mc_home() / e["path"]) != e["sha256"]]
                log(f"Файлов: {len(files)}, требует скачивания: {len(todo)}")
                STATE["progress"] = 0
                STATE["total"] = max(1, len(files))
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
