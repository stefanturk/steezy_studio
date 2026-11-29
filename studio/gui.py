#!/usr/bin/env python3
"""Steezy Studio's window: one tile per tool, open it, see its version.

Same shape as the other tools: pywebview shows ui/index.html and hands the
page this Api object. Every method returns plain data and none of them raises;
a problem with one tool is a message on its tile.

Run it with:  python3 -m studio.gui
"""
from __future__ import annotations

import os
import subprocess
import threading
from typing import Optional

import sys

from studio import feedback, gear, installer, invite, platform_paths, registry, share, updater

UI_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "index.html")
APP_NAME = "Steezy Studio"
WINDOW_SIZE = (760, 780)  # six tools with their update notes fit without scrolling; fits a 13-inch laptop
APP_DIRS = ("/Applications", os.path.expanduser("~/Applications"))   # builds go to /Applications now; the old home one is still found


def _git(path: str, *args: str) -> Optional[str]:
    try:
        # --no-optional-locks: `status` must not rewrite the index (it would also clash with a pull)
        r = subprocess.run(["git", "--no-optional-locks", "-C", path, *args], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=10, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, GIT_TERMINAL_PROMPT="0"), **platform_paths.no_window())
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


_VERSIONS: dict = {}           # path -> (git state stamp, time, answer)
_VERSION_TTL = 5.0             # local edits ("has local changes") show within this many seconds


def _git_stamp(path: str) -> tuple:
    """Changes whenever a commit, pull, checkout, fetch or `git add` happens in the folder."""
    out = []
    for f in ("HEAD", "index", os.path.join("logs", "HEAD"), "FETCH_HEAD", "packed-refs"):
        try:
            out.append(os.stat(os.path.join(path, ".git", f)).st_mtime_ns)
        except OSError:
            out.append(None)
    return tuple(out)


def version_of(path: str) -> dict:
    """Short commit, its date, whether the folder has local changes (to files git knows; a stray
    untracked file is not one), and how many commits the last-fetched upstream is ahead (None if
    unknown). Offline. Cached: the page asks for every tool every 0.7 s during an update, which was
    about 20 git processes a poll."""
    import time
    stamp, now = _git_stamp(path), time.monotonic()
    hit = _VERSIONS.get(path)
    if hit and hit[0] == stamp and now - hit[1] < _VERSION_TTL:
        return dict(hit[2])
    sha = _git(path, "rev-parse", "--short", "HEAD")
    if sha is None:
        v = {"sha": None, "date": None, "dirty": False, "behind": None}
    else:
        date = _git(path, "log", "-1", "--format=%cs") or ""
        dirty = bool(_git(path, "status", "--porcelain", "--untracked-files=no"))
        behind = _git(path, "rev-list", "--count", "HEAD..@{u}")
        v = {"sha": sha, "date": date, "dirty": dirty, "behind": int(behind) if behind and behind.isdigit() else None}
    _VERSIONS[path] = (stamp, now, v)
    return dict(v)


def find_app(app_name: str, dirs=APP_DIRS) -> Optional[str]:
    for d in dirs:
        p = os.path.join(d, app_name)
        if os.path.isdir(p):
            return p
    return None


def app_for(t, app_dirs=APP_DIRS) -> Optional[str]:
    """Where the tool can be started from: the built .app on a Mac; on Windows the
    source folder, if the registry says how to run it."""
    if platform_paths.is_windows():
        return t.path if t.windows_run else None
    return find_app(t.app, app_dirs)


class Api:
    def __init__(self, registry_path: Optional[str] = None, root: Optional[str] = None, app_dirs=APP_DIRS):
        self._registry_path, self._root, self._app_dirs = registry_path, root, app_dirs
        self._lock = threading.Lock()
        self._running = False
        self._results: list = []
        self._update_kw: dict = {}      # tests inject refresh/build here
        self._studio_tool = None        # tests inject the Studio's own clone here
        self._install_kw: dict = {}     # tests inject clone/refresh/build here
        self._installing: Optional[str] = None
        self._working_on: Optional[str] = None   # the tool an update is on right now
        self._queued: set = set()                # tools an update hasn't reached yet
        self._skipped: set = set()               # opened while queued: this run passes them by
        self._phase = ""                         # what the current update/install step is doing
        self._total = 0                          # tools in this run, for the overall bar
        updater.phase_hook = lambda text: setattr(self, "_phase", text)

    def _tools(self):
        return registry.load_tools(self._registry_path, self._root)

    def list_tools(self) -> list:
        out = []
        for t in self._tools():
            item = {"id": t.id, "name": t.name, "state": t.state, "message": t.message,
                    "usable": t.usable, "version": None, "dirty": False, "behind": None, "app": None,
                    "installable": t.state in (registry.NOT_INSTALLED, registry.NO_ACCESS),
                    "installing": self._installing == t.id,
                    "phase": self._phase if (self._installing == t.id or self._working_on == t.id) else "",
                    "updating": self._working_on == t.id, "waiting": t.id in self._queued,
                    "openable": False, "about": t.about, "icon": t.icon, "group": t.group, "needs": list(t.needs or []),
                    "private": t.private, "supported": t.state != registry.UNSUPPORTED}
            # The page shows a tile only for tools this computer has (or is getting, or that are
            # stuck and need a word). The rest are offered under "Get another Steezy app".
            item["shown"] = bool(t.usable or item["installing"]
                                 or (not item["installable"] and item["supported"]))
            if t.usable:
                item.update(version_of(t.path), app=app_for(t, self._app_dirs))
                item["version"] = item.pop("sha")
                # Open only once the tool is really there: not mid-install or mid-update. One still
                # waiting its turn opens, and the update then passes it by (see open_tool).
                item["openable"] = bool(item["app"]) and not (item["installing"] or item["updating"])
            out.append(item)
        return out

    def needs_update(self) -> bool:
        """Whether anything is behind GitHub, or cloned but never built - what
        the page checks on launch to decide to update on its own."""
        st = self._studio()
        for t in self._tools() + ([st] if st else []):
            if not t.usable:
                continue
            if (version_of(t.path)["behind"] or 0) > 0:
                return True
            if t is not st and app_for(t, self._app_dirs) is None:
                failed = updater.build_failed_at(t)
                if not failed or failed != _git(t.path, "rev-parse", "HEAD"):
                    return True             # never built, or new code since the build failed
        return False

    def check_updates(self) -> dict:
        """Fetch every tool and the Studio itself (slow, so the page calls this
        after it has drawn), then say how far behind the Studio is."""
        st = self._studio()
        updater.fetch_quietly(self._tools() + ([st] if st else []))
        return dict(self.studio_status(), update_needed=self.needs_update())

    def _studio(self):
        return self._studio_tool or registry.studio_tool()

    # ---- Feedback: a note from a tester goes to the shared sheet (see feedback.py).
    def feedback_options(self) -> dict:
        """Whether to show the Send feedback link, which tools it can name, and notes waiting to send."""
        if not feedback.enabled():
            return {"enabled": False, "tools": [], "pending": 0}
        return {"enabled": True, "tools": [{"id": t.id, "name": t.name} for t in self._tools()],
                "pending": feedback.flush()}

    def send_feedback(self, note: str, tool: str = "", include_log: bool = True) -> dict:
        try:
            st = self._studio()
            version = version_of(st.path)["sha"] if st and st.usable else None
            return feedback.send(note, tool, bool(include_log), version or "?")
        except Exception as e:      # never leave the page spinning
            return {"ok": False, "message": "Couldn't send: %s" % e}

    def studio_status(self) -> dict:
        st = self._studio()
        if not st:
            return {"known": False, "behind": None}
        v = version_of(st.path)
        return {"known": True, "behind": v["behind"], "dirty": v["dirty"]}

    def open_tool(self, tool_id: str) -> dict:
        for t in self._tools():
            if t.id != tool_id:
                continue
            if not t.usable:
                return {"ok": False, "message": t.message}
            app = app_for(t, self._app_dirs)
            if not app:
                return {"ok": False, "message": "%s hasn't been built yet. Press Update to build it." % t.name}
            with self._lock:       # never open an app that is being rebuilt; a waiting one leaves the queue
                if tool_id in (self._working_on, self._installing):
                    return {"ok": False, "message": "%s is updating. It opens when that's done." % t.name}
                if tool_id in self._queued:
                    self._queued.discard(tool_id)
                    self._skipped.add(tool_id)
            try:
                if platform_paths.is_windows():
                    py = platform_paths.python_in(platform_paths.engine_dir(), windowed=True)
                    subprocess.Popen([py, *t.windows_run], cwd=t.path)
                else:
                    subprocess.Popen(["open", app])
            except OSError as e:
                return {"ok": False, "message": "Couldn't open %s: %s" % (t.name, e)}
            return {"ok": True, "message": ""}
        return {"ok": False, "message": "Steezy Studio doesn't know that tool."}


    # ---- Gear
    def gear_list(self) -> dict:
        return gear.load_gear()

    def open_link(self, url: str) -> dict:
        return gear.open_link(url)

    # ---- Share with friends
    def share_options(self) -> dict:
        return share.share_options(self._tools())

    def copy_text(self, text: str) -> dict:
        """Put text on the clipboard. The page falls back to its own copy if this says no."""
        cmd = ["clip"] if sys.platform.startswith("win") else ["pbcopy"]
        try:
            subprocess.run(cmd, input=str(text), text=True, timeout=5, check=True, **platform_paths.no_window())
        except (OSError, subprocess.SubprocessError):
            return {"ok": False}
        return {"ok": True}

    def invite_friend(self, username: str, tool_ids=None) -> list:
        """Really sends GitHub invites (the page asks Stefan to confirm first)."""
        return invite.invite(str(username or "").strip(), list(tool_ids or []) or None, send=True,
                             tools=self._tools())

    # ---- Update all: runs on a worker thread, the page polls update_status().
    def update_all(self) -> dict:
        with self._lock:
            if self._running:
                return {"started": False}
            self._running, self._results, self._phase = True, [], ""
        threading.Thread(target=self._do_update, daemon=True).start()
        return {"started": True}

    # A tool that couldn't update still opens, at the version it has.
    _KEEPS_OLD = (updater.NO_NETWORK, updater.SKIPPED_DIRTY, updater.SKIPPED_AHEAD,
                  updater.SKIPPED_DIVERGED, updater.BUILD_FAILED, updater.GIT_PROBLEM,
                  updater.UNSIGNED)

    def _skip(self, t) -> bool:
        """Asked by the update just before it starts on `t`: pass it by if it was opened while waiting.
        Otherwise mark it as being worked on, under the same lock open_tool uses, so it can't open now."""
        with self._lock:
            if t.id in self._skipped:
                return True
            self._queued.discard(t.id)
            self._working_on = t.id
            return False

    def _do_update(self):
        tools, studio = self._tools(), self._studio()
        self._queued = {t.id for t in tools + ([studio] if studio else []) if t.usable}
        self._skipped = set()
        self._total = len(self._queued)

        def started(t):
            self._queued.discard(t.id)
            self._phase = ""
            self._working_on = t.id

        def finished(r):
            if r.status in self._KEEPS_OLD and r.id != "studio":
                r.message += " You can still open the version you have."
            self._working_on = None
            self._results.append(r.__dict__)

        try:
            updater.update_all(
                tools, on_result=finished, on_start=started, skip=self._skip,
                app_exists=lambda t: t.id == "studio" or app_for(t, self._app_dirs) is not None,
                studio=studio,
                **self._update_kw)
        finally:
            self._working_on, self._queued = None, set()
            self._running = False

    def update_status(self) -> dict:
        return {"running": self._running, "results": list(self._results), "installing": self._installing,
                "total": self._total or 1, "done": len(self._results), "phase": self._phase}

    # ---- Install one tool: same worker and polling as Update all, so only one
    # of the two runs at a time and a 2GB download never freezes the window.
    def install_tool(self, tool_id: str) -> dict:
        tool = next((t for t in self._tools() if t.id == tool_id), None)
        if tool is None:
            return {"started": False, "message": "Steezy Studio doesn't know that tool."}
        with self._lock:
            if self._running:
                return {"started": False, "message": "Wait for the current update or install to finish."}
            self._running, self._results, self._installing = True, [], tool.id
            self._total, self._phase = 1, ""
        threading.Thread(target=self._do_install, args=(tool,), daemon=True).start()
        return {"started": True, "message": ""}

    def _do_install(self, tool):
        try:
            try:
                res = installer.install_tool(tool, **self._install_kw)
            except Exception as e:  # never leave the page spinning
                res = updater.Result(tool.id, tool.name, installer.INSTALL_FAILED, "Unexpected problem: %s" % e)
            self._results.append(res.__dict__)
        finally:
            self._installing = None
            self._running = False


# What ui/index.html calls, and all it can call. They are exposed by exact name (window.expose), not by
# handing pywebview the Api as js_api: pywebview resolves a js_api call by following a dotted path,
# underscores and all, so the page could otherwise reach anything the Api object holds.
PAGE_FUNCTIONS = ("list_tools", "check_updates", "feedback_options", "send_feedback", "open_tool",
                  "share_options", "copy_text", "invite_friend", "update_all", "update_status", "install_tool", "gear_list", "open_link")


def expose_api(window, api: "Api") -> None:
    def named(name):
        method = getattr(api, name)

        def call(*args):
            return method(*args)
        call.__name__ = call.__qualname__ = name
        return call
    window.expose(*[named(n) for n in PAGE_FUNCTIONS])


def main():
    import webview  # imported here so the Api above stays testable without it

    api = Api()
    platform_paths.windows_app_identity("studio")
    platform_paths.use_private_git()
    window = webview.create_window(APP_NAME, UI_FILE, width=WINDOW_SIZE[0], height=WINDOW_SIZE[1],
                                   min_size=(520, 420))
    expose_api(window, api)
    threading.Thread(target=feedback.trim_logs, daemon=True).start()     # logs never grow without end
    ico = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icon.ico")
    window.events.shown += lambda: platform_paths.set_window_icon(APP_NAME, ico)
    webview.start()


if __name__ == "__main__":
    main()
