"""App database with static JSON + Windows Registry discovery."""

import json
import logging
import os
import sys

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore[assignment]
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Resolve {user} placeholder in paths
_USERNAME = os.environ.get("USERNAME") or os.environ.get("USER") or ""


@dataclass
class AppInfo:
    name: str
    id: str
    aliases: list[str]
    category: str
    executable: str
    launch_cmd: str
    process_name: str
    default_paths: list[str]
    registry_key: str = ""
    installed: bool = False
    installed_path: str = ""
    supports_args: bool = False
    common_args: dict[str, str] = field(default_factory=dict)


def _expand_path(p: str) -> str:
    """Replace {user} placeholder with actual username."""
    return p.replace("{user}", _USERNAME)


def _similarity_ratio(a: str, b: str) -> float:
    """Simple Levenshtein-based similarity ratio between two strings.

    Returns a value between 0.0 (completely different) and 1.0 (identical).
    """
    a, b = a.lower(), b.lower()
    if a == b:
        return 1.0
    len_a, len_b = len(a), len(b)
    if len_a == 0 or len_b == 0:
        return 0.0

    # Optimized two-row Levenshtein
    prev = list(range(len_b + 1))
    curr = [0] * (len_b + 1)
    for i in range(1, len_a + 1):
        curr[0] = i
        for j in range(1, len_b + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev, curr = curr, prev

    distance = prev[len_b]
    max_len = max(len_a, len_b)
    return 1.0 - (distance / max_len)


def _match_score(query: str, app: AppInfo) -> float:
    """Compute best match score for a query against an app's name, id, and aliases."""
    query_lower = query.lower()
    candidates = [app.name.lower(), app.id.lower()] + [a.lower() for a in app.aliases]

    best = 0.0
    for candidate in candidates:
        # Exact match
        if query_lower == candidate:
            return 1.0
        # Substring match bonus
        if query_lower in candidate or candidate in query_lower:
            score = 0.8 + 0.2 * _similarity_ratio(query_lower, candidate)
            best = max(best, score)
        else:
            best = max(best, _similarity_ratio(query_lower, candidate))
    return best


class AppDatabase:
    """Singleton app database combining static JSON data with registry discovery."""

    _instance: "AppDatabase | None" = None

    def __new__(cls) -> "AppDatabase":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return
        self._apps: dict[str, AppInfo] = {}
        self._initialized = True

    def initialize(self) -> None:
        """Load static DB, scan registry, verify paths. Call from asyncio.to_thread."""
        self._load_static_db()
        self._scan_registry()
        self._verify_paths()
        logger.info(
            f"AppDatabase ready: {len(self._apps)} apps, "
            f"{sum(1 for a in self._apps.values() if a.installed)} installed"
        )

    def _load_static_db(self) -> None:
        """Load apps from data/apps.json."""
        from config import get_config_path
        db_path = get_config_path("apps.json")
        if not db_path.exists():
            logger.error(f"Static app database not found: {db_path}. "
                         f"AppDatabase will have no pre-loaded entries.")
            return

        try:
            with open(db_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except json.JSONDecodeError as e:
            logger.error(f"apps.json is corrupted (invalid JSON): {e}. "
                         f"AppDatabase will have no pre-loaded entries.")
            return
        except OSError as e:
            logger.error(f"Cannot read apps.json: {e}")
            return

        entries = data if isinstance(data, list) else data.get("apps", [])
        for entry in entries:
            app = AppInfo(
                name=entry["name"],
                id=entry["id"],
                aliases=entry.get("aliases", []),
                category=entry.get("category", "other"),
                executable=entry["executable"],
                launch_cmd=entry.get("launch_cmd", ""),
                process_name=entry.get("process_name", ""),
                default_paths=[_expand_path(p) for p in entry.get("default_paths", [])],
                registry_key=entry.get("registry_key", ""),
                supports_args=entry.get("supports_args", False),
                common_args=entry.get("common_args", {}),
            )
            self._apps[app.id] = app

        logger.debug(f"Loaded {len(self._apps)} apps from static DB")

    def _scan_registry(self) -> None:
        """Scan Windows Registry for installed applications."""
        if winreg is None:
            logger.debug("Skipping registry scan (not Windows)")
            return

        registry_paths = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]

        discovered: dict[str, dict[str, str]] = {}

        for hive, path in registry_paths:
            try:
                key = winreg.OpenKey(hive, path)
            except OSError:
                continue

            try:
                i = 0
                while True:
                    try:
                        subkey_name = winreg.EnumKey(key, i)
                        i += 1
                    except OSError:
                        break

                    try:
                        subkey = winreg.OpenKey(key, subkey_name)
                    except OSError:
                        continue

                    try:
                        info = {}
                        for value_name in ("DisplayName", "InstallLocation", "DisplayIcon", "UninstallString"):
                            try:
                                val, _ = winreg.QueryValueEx(subkey, value_name)
                                if val and isinstance(val, str):
                                    info[value_name] = val.strip()
                            except OSError:
                                pass

                        display_name = info.get("DisplayName", "")
                        if display_name:
                            discovered[display_name] = info
                    finally:
                        winreg.CloseKey(subkey)
            finally:
                winreg.CloseKey(key)

        logger.debug(f"Registry scan found {len(discovered)} entries")

        # Merge registry data into known apps
        for app in self._apps.values():
            if not app.registry_key:
                continue
            reg_key_lower = app.registry_key.lower()
            for display_name, info in discovered.items():
                if reg_key_lower in display_name.lower():
                    self._enrich_from_registry(app, info)
                    break

        # Add unknown registry apps that have executables
        known_names = {a.name.lower() for a in self._apps.values()}
        for display_name, info in discovered.items():
            if display_name.lower() in known_names:
                continue
            exe_path = self._extract_exe_from_registry(info)
            if not exe_path:
                continue
            # Skip entries without a real display name
            if not display_name or len(display_name) < 2:
                continue

            app_id = display_name.lower().replace(" ", "_").replace(".", "")[:32]
            # Avoid id collisions
            if app_id in self._apps:
                continue

            exe_name = os.path.basename(exe_path)
            app = AppInfo(
                name=display_name,
                id=app_id,
                aliases=[display_name.lower()],
                category="other",
                executable=exe_name,
                launch_cmd=f'"{exe_path}"',
                process_name=os.path.splitext(exe_name)[0],
                default_paths=[exe_path],
                registry_key=display_name,
                installed=True,
                installed_path=exe_path,
            )
            self._apps[app_id] = app

    def _enrich_from_registry(self, app: AppInfo, info: dict[str, str]) -> None:
        """Enrich a static app entry with registry-discovered data."""
        exe_path = self._extract_exe_from_registry(info)
        if exe_path and os.path.isfile(exe_path):
            app.installed = True
            app.installed_path = exe_path
            return

        install_loc = info.get("InstallLocation", "")
        if install_loc and os.path.isdir(install_loc):
            candidate = os.path.join(install_loc, app.executable)
            if os.path.isfile(candidate):
                app.installed = True
                app.installed_path = candidate

    @staticmethod
    def _is_uninstaller(path: str) -> bool:
        """Check if an exe path looks like an uninstaller."""
        base = os.path.basename(path).lower()
        return any(kw in base for kw in ("unins", "uninst", "uninstall", "remove", "setup"))

    def _extract_exe_from_registry(self, info: dict[str, str]) -> str:
        """Extract a valid exe path from registry info dict."""
        # Try DisplayIcon first (often full path to exe)
        icon = info.get("DisplayIcon", "")
        if icon:
            # Strip icon index like ",0"
            path = icon.split(",")[0].strip().strip('"')
            if path.lower().endswith(".exe") and os.path.isfile(path) and not self._is_uninstaller(path):
                return path

        # Try InstallLocation + common exe names
        install_loc = info.get("InstallLocation", "")
        if install_loc and os.path.isdir(install_loc):
            for fname in os.listdir(install_loc):
                if fname.lower().endswith(".exe") and not self._is_uninstaller(fname):
                    full = os.path.join(install_loc, fname)
                    if os.path.isfile(full):
                        return full

        # Try UninstallString as last resort (sometimes contains the main exe)
        uninstall = info.get("UninstallString", "")
        if uninstall:
            if '"' in uninstall:
                parts = uninstall.split('"')
                path = parts[1] if len(parts) > 1 else ""
            elif uninstall.strip():
                path = uninstall.split()[0]
            else:
                path = ""
            path = path.strip()
            if path.lower().endswith(".exe") and os.path.isfile(path):
                if not self._is_uninstaller(path):
                    return path

        return ""

    def _verify_paths(self) -> None:
        """Check default_paths for apps not yet marked as installed."""
        for app in self._apps.values():
            if app.installed:
                continue
            for p in app.default_paths:
                if os.path.isfile(p):
                    app.installed = True
                    app.installed_path = p
                    break

    # --- Public API ---

    def find_app(self, query: str) -> AppInfo | None:
        """Find app by exact name, id, or alias match."""
        query_lower = query.lower().strip()
        for app in self._apps.values():
            if query_lower == app.id.lower():
                return app
            if query_lower == app.name.lower():
                return app
            if query_lower in [a.lower() for a in app.aliases]:
                return app
        return None

    def search_apps(self, query: str, limit: int = 5) -> list[AppInfo]:
        """Fuzzy search apps by query. Returns best matches sorted by relevance."""
        query = query.strip()
        if not query:
            return []

        scored: list[tuple[float, AppInfo]] = []
        for app in self._apps.values():
            score = _match_score(query, app)
            if score > 0.3:
                scored.append((score, app))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [app for _, app in scored[:limit]]

    def get_by_category(self, category: str) -> list[AppInfo]:
        """List all apps in a given category."""
        cat_lower = category.lower().strip()
        return [app for app in self._apps.values() if app.category.lower() == cat_lower]

    def is_installed(self, app_id: str) -> bool:
        """Check if an app is actually available on this PC."""
        app = self._apps.get(app_id)
        return app.installed if app else False

    def get_all_apps(self) -> list[AppInfo]:
        """Return all known apps."""
        return list(self._apps.values())

    def get_installed_apps(self) -> list[AppInfo]:
        """Return only installed apps."""
        return [app for app in self._apps.values() if app.installed]
