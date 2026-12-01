"""Wayland/Linux in-place paste via xdg-desktop-portal RemoteDesktop (D-Bus)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import time
from typing import Any
from uuid import uuid4

PORTAL_BUS_NAME = "org.freedesktop.portal.Desktop"
PORTAL_OBJECT_PATH = "/org/freedesktop/portal/desktop"
REMOTE_DESKTOP_IFACE = "org.freedesktop.portal.RemoteDesktop"
REQUEST_IFACE = "org.freedesktop.portal.Request"
SESSION_IFACE = "org.freedesktop.portal.Session"
DBUS_PROPERTIES_IFACE = "org.freedesktop.DBus.Properties"

DEVICE_KEYBOARD = 1
PERSIST_MODE_UNTIL_REVOKED = 2

# Linux evdev keycodes (<linux/input-event-codes.h>)
EVDEV_KEY_LEFTCTRL = 29
EVDEV_KEY_V = 47

KEY_STATE_RELEASED = 0
KEY_STATE_PRESSED = 1


class PortalPasteError(RuntimeError):
    """Raised when xdg-desktop-portal RemoteDesktop fails or is cancelled."""

    def __init__(
        self,
        message: str,
        *,
        cancelled: bool = False,
        reason: str = "failed",
    ) -> None:
        super().__init__(message)
        self.cancelled = cancelled
        self.reason = "cancelled" if cancelled else reason


def _load_gio_glib() -> tuple[Any, Any] | None:
    try:
        from gi.repository import Gio, GLib

        return Gio, GLib
    except Exception:
        return None


def _make_request_path(connection: Any, token: str) -> str:
    unique_name = (connection.get_unique_name() or "").lstrip(":").replace(".", "_")
    return f"/org/freedesktop/portal/desktop/request/{unique_name}/{token}"


def _unpack_variant_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if hasattr(raw, "unpack"):
        unpacked = raw.unpack()
        if isinstance(unpacked, dict):
            return unpacked
    return {}


def is_remote_desktop_portal_available(timeout_ms: int = 800) -> bool:
    """Return True if org.freedesktop.portal.RemoteDesktop supports keyboard injection."""
    mods = _load_gio_glib()
    if mods is None:
        return False
    Gio, GLib = mods

    try:
        conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = conn.call_sync(
            PORTAL_BUS_NAME,
            PORTAL_OBJECT_PATH,
            DBUS_PROPERTIES_IFACE,
            "Get",
            GLib.Variant("(ss)", (REMOTE_DESKTOP_IFACE, "AvailableDeviceTypes")),
            GLib.VariantType("(v)"),
            Gio.DBusCallFlags.NONE,
            timeout_ms,
            None,
        )
        available_types = int(res.unpack()[0])
        return bool(available_types & DEVICE_KEYBOARD)
    except Exception:
        return False


def _subscribe_portal_response(
    connection: Any,
    gio_mod: Any,
    request_path: str,
    handler: Callable[..., None],
) -> int:
    return connection.signal_subscribe(
        PORTAL_BUS_NAME,
        REQUEST_IFACE,
        "Response",
        request_path,
        None,
        gio_mod.DBusSignalFlags.NONE,
        handler,
    )


def _cleanup_portal_wait(
    connection: Any,
    ctx: Any,
    sub_ids: list[int],
    timeout_id: int | None,
) -> None:
    if timeout_id is not None:
        source = ctx.find_source_by_id(timeout_id)
        if source is not None:
            source.destroy()
    for sub_id in sub_ids:
        try:
            connection.signal_unsubscribe(sub_id)
        except Exception:
            pass
    ctx.pop_thread_default()


def _extract_portal_response(
    method_name: str,
    result_holder: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    if "error" in result_holder:
        raise PortalPasteError(
            f"Portal {method_name} response error: {result_holder['error']}"
        ) from result_holder["error"]
    if result_holder.get("timeout"):
        raise PortalPasteError(f"Portal {method_name} timed out", reason="timeout")
    if "response" not in result_holder:
        raise PortalPasteError(f"Portal {method_name} ended without a response")
    return result_holder["response"]


def _call_portal_request(
    connection: Any,
    method_name: str,
    params: Any,
    expected_request_path: str,
    *,
    timeout_seconds: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    """Invoke a portal method returning a Request handle and wait for its Response signal."""
    mods = _load_gio_glib()
    if mods is None:
        raise PortalPasteError("PyGObject Gio/GLib is unavailable")
    Gio, GLib = mods

    ctx = GLib.MainContext.new()
    loop = GLib.MainLoop.new(ctx, False)
    result_holder: dict[str, Any] = {}
    sub_ids: list[int] = []
    timeout_id: int | None = None

    def _on_response(
        _conn: Any,
        _sender: str | None,
        _object_path: str,
        _iface: str,
        _signal: str,
        signal_params: Any,
    ) -> None:
        if "response" in result_holder:
            return
        try:
            unpacked = signal_params.unpack()
            code = int(unpacked[0])
            results = _unpack_variant_dict(unpacked[1]) if len(unpacked) > 1 else {}
            result_holder["response"] = (code, results)
        except Exception as exc:
            result_holder["error"] = exc
        if loop.is_running():
            loop.quit()

    def _on_timeout() -> bool:
        result_holder["timeout"] = True
        if loop.is_running():
            loop.quit()
        return False

    ctx.push_thread_default()
    try:
        sub_ids.append(_subscribe_portal_response(connection, Gio, expected_request_path, _on_response))
        reply = connection.call_sync(
            PORTAL_BUS_NAME,
            PORTAL_OBJECT_PATH,
            REMOTE_DESKTOP_IFACE,
            method_name,
            params,
            GLib.VariantType("(o)"),
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )
        actual_request_path = str(reply.unpack()[0])
        if actual_request_path and actual_request_path != expected_request_path:
            sub_ids.append(_subscribe_portal_response(connection, Gio, actual_request_path, _on_response))

        if "response" not in result_holder and "error" not in result_holder:
            timeout_source = GLib.timeout_source_new(max(100, int(timeout_seconds * 1000)))
            timeout_source.set_callback(lambda _ud=None: _on_timeout())
            timeout_id = timeout_source.attach(ctx)
            loop.run()
    except Exception as exc:
        raise PortalPasteError(f"Portal {method_name} failed: {exc}") from exc
    finally:
        _cleanup_portal_wait(connection, ctx, sub_ids, timeout_id)

    return _extract_portal_response(method_name, result_holder)


@dataclass
class PortalSession:
    """Active xdg-desktop-portal RemoteDesktop session capable of injecting Ctrl+V."""

    connection: Any
    session_handle: str
    restore_token: str = ""
    devices: int = 0
    closed: bool = False
    stale_token_cleared: bool = False

    def _notify_keycode(self, keycode: int, state: int) -> None:
        mods = _load_gio_glib()
        if mods is None:
            raise PortalPasteError("PyGObject Gio/GLib is unavailable")
        Gio, GLib = mods
        self.connection.call_sync(
            PORTAL_BUS_NAME,
            PORTAL_OBJECT_PATH,
            REMOTE_DESKTOP_IFACE,
            "NotifyKeyboardKeycode",
            GLib.Variant("(oa{sv}iu)", (self.session_handle, {}, keycode, state)),
            None,
            Gio.DBusCallFlags.NONE,
            2000,
            None,
        )

    def send_ctrl_v(self, *, key_delay: float = 0.015) -> None:
        """Inject Ctrl+V (evdev LeftCtrl + V) into the currently focused window."""
        if self.closed:
            raise PortalPasteError("RemoteDesktop session is already closed")

        ctrl_down = False
        v_down = False
        try:
            self._notify_keycode(EVDEV_KEY_LEFTCTRL, KEY_STATE_PRESSED)
            ctrl_down = True
            if key_delay > 0:
                time.sleep(key_delay)
            self._notify_keycode(EVDEV_KEY_V, KEY_STATE_PRESSED)
            v_down = True
            if key_delay > 0:
                time.sleep(key_delay)
            self._notify_keycode(EVDEV_KEY_V, KEY_STATE_RELEASED)
            v_down = False
            if key_delay > 0:
                time.sleep(key_delay)
            self._notify_keycode(EVDEV_KEY_LEFTCTRL, KEY_STATE_RELEASED)
            ctrl_down = False
        except Exception as exc:
            # Never leave modifier keys stuck pressed on partial failures.
            if v_down:
                try:
                    self._notify_keycode(EVDEV_KEY_V, KEY_STATE_RELEASED)
                except Exception:
                    pass
            if ctrl_down:
                try:
                    self._notify_keycode(EVDEV_KEY_LEFTCTRL, KEY_STATE_RELEASED)
                except Exception:
                    pass
            raise PortalPasteError(f"Failed to send Ctrl+V via RemoteDesktop portal: {exc}") from exc

    def close(self) -> None:
        """Close the RemoteDesktop session so the desktop indicator clears immediately."""
        if self.closed:
            return
        self.closed = True
        mods = _load_gio_glib()
        if mods is None:
            return
        Gio, _GLib = mods
        try:
            self.connection.call_sync(
                PORTAL_BUS_NAME,
                self.session_handle,
                SESSION_IFACE,
                "Close",
                None,
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
        except Exception:
            pass


def _close_handle(connection: Any, session_handle: str) -> None:
    if not session_handle:
        return
    mods = _load_gio_glib()
    if mods is None:
        return
    Gio, _GLib = mods
    try:
        connection.call_sync(
            PORTAL_BUS_NAME,
            session_handle,
            SESSION_IFACE,
            "Close",
            None,
            None,
            Gio.DBusCallFlags.NONE,
            1000,
            None,
        )
    except Exception:
        pass


def _create_portal_session(conn: Any, glib_mod: Any) -> str:
    create_token = f"wa_create_{uuid4().hex[:12]}"
    session_token = f"wa_sess_{uuid4().hex[:12]}"
    create_opts = {
        "handle_token": glib_mod.Variant("s", create_token),
        "session_handle_token": glib_mod.Variant("s", session_token),
    }
    code, results = _call_portal_request(
        conn,
        "CreateSession",
        glib_mod.Variant("(a{sv})", (create_opts,)),
        _make_request_path(conn, create_token),
        timeout_seconds=8.0,
    )
    if code != 0:
        raise PortalPasteError(f"RemoteDesktop CreateSession failed (code {code})")

    session_handle = str(results.get("session_handle") or "")
    if not session_handle:
        raise PortalPasteError("RemoteDesktop CreateSession returned no session_handle")
    return session_handle


def _select_portal_devices_once(
    conn: Any,
    glib_mod: Any,
    session_handle: str,
    token_value: str,
) -> int:
    sel_token = f"wa_sel_{uuid4().hex[:12]}"
    sel_opts: dict[str, Any] = {
        "handle_token": glib_mod.Variant("s", sel_token),
        "types": glib_mod.Variant("u", DEVICE_KEYBOARD),
        "persist_mode": glib_mod.Variant("u", PERSIST_MODE_UNTIL_REVOKED),
    }
    if token_value:
        sel_opts["restore_token"] = glib_mod.Variant("s", token_value)
    sel_code, _sel_results = _call_portal_request(
        conn,
        "SelectDevices",
        glib_mod.Variant("(oa{sv})", (session_handle, sel_opts)),
        _make_request_path(conn, sel_token),
        timeout_seconds=8.0,
    )
    return sel_code


def _select_portal_devices(
    conn: Any,
    glib_mod: Any,
    session_handle: str,
    restore_token: str,
) -> bool:
    stale_token_cleared = False
    sel_code = _select_portal_devices_once(conn, glib_mod, session_handle, restore_token)
    if sel_code != 0 and restore_token:
        # Retry without stale restore_token if portal rejected it
        stale_token_cleared = True
        sel_code = _select_portal_devices_once(conn, glib_mod, session_handle, "")
    if sel_code != 0:
        raise PortalPasteError(f"RemoteDesktop SelectDevices failed (code {sel_code})")
    return stale_token_cleared


def _start_portal_session(
    conn: Any,
    glib_mod: Any,
    session_handle: str,
    parent_window: str,
    timeout_seconds: float,
) -> tuple[int, str]:
    start_token = f"wa_start_{uuid4().hex[:12]}"
    start_opts = {"handle_token": glib_mod.Variant("s", start_token)}
    start_code, start_results = _call_portal_request(
        conn,
        "Start",
        glib_mod.Variant("(osa{sv})", (session_handle, parent_window or "", start_opts)),
        _make_request_path(conn, start_token),
        timeout_seconds=timeout_seconds,
    )
    if start_code == 1:
        raise PortalPasteError("RemoteDesktop permission cancelled by user", cancelled=True)
    if start_code != 0:
        raise PortalPasteError(f"RemoteDesktop Start failed (code {start_code})")

    devices = int(start_results.get("devices", 0))
    if not (devices & DEVICE_KEYBOARD):
        raise PortalPasteError(
            "RemoteDesktop portal did not grant keyboard access",
            reason="unavailable",
        )
    return devices, str(start_results.get("restore_token") or "")


def open_remote_desktop_session(
    *,
    restore_token: str = "",
    parent_window: str = "",
    timeout_seconds: float = 60.0,
) -> PortalSession:
    """Create, select keyboard device, and start an xdg-desktop-portal RemoteDesktop session."""
    mods = _load_gio_glib()
    if mods is None:
        raise PortalPasteError("PyGObject Gio/GLib is unavailable")
    Gio, GLib = mods

    try:
        conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except Exception as exc:
        raise PortalPasteError(f"Could not connect to session D-Bus: {exc}") from exc

    session_handle = _create_portal_session(conn, GLib)
    try:
        stale_token_cleared = _select_portal_devices(conn, GLib, session_handle, restore_token)
        devices, new_token = _start_portal_session(
            conn,
            GLib,
            session_handle,
            parent_window,
            timeout_seconds,
        )
    except PortalPasteError:
        _close_handle(conn, session_handle)
        raise

    return PortalSession(
        connection=conn,
        session_handle=session_handle,
        restore_token=new_token,
        devices=devices,
        stale_token_cleared=stale_token_cleared,
    )


def _load_gdk_wayland_toplevel() -> Any | None:
    try:
        import gi

        gi.require_version("GdkWayland", "4.0")
        from gi.repository import GdkWayland

        return GdkWayland.WaylandToplevel
    except Exception:
        return None


def _make_wayland_cleanup(toplevel: Any) -> Callable[[], None]:
    def _cleanup() -> None:
        try:
            toplevel.unexport_handle()
        except Exception:
            pass

    return _cleanup


def _remove_glib_source(mods: tuple[Any, Any] | None, timeout_id: int | None) -> None:
    if timeout_id is None or mods is None:
        return
    try:
        mods[1].source_remove(timeout_id)
    except Exception:
        pass


def _export_wayland_parent_handle(
    surface: Any,
    callback: Callable[[str, Callable[[], None]], None],
    noop: Callable[[], None],
) -> bool:
    toplevel_type = _load_gdk_wayland_toplevel()
    if toplevel_type is None or not isinstance(surface, toplevel_type):
        return False

    called = False
    timeout_id: int | None = None
    mods = _load_gio_glib()

    def _finish(handle_str: str, cleanup_fn: Callable[[], None]) -> None:
        nonlocal called, timeout_id
        if called:
            return
        called = True
        _remove_glib_source(mods, timeout_id)
        timeout_id = None
        callback(handle_str, cleanup_fn)

    def _on_exported(toplevel: Any, handle: str | None, *_user_data: Any) -> None:
        _finish(f"wayland:{handle}" if handle else "", _make_wayland_cleanup(toplevel))

    def _on_export_timeout() -> bool:
        _finish("", noop)
        return False

    try:
        if surface.export_handle(_on_exported):
            if not called and mods is not None:
                timeout_id = mods[1].timeout_add(400, _on_export_timeout)
            return True
    except Exception:
        pass
    return False


def _export_x11_parent_handle(surface: Any) -> str:
    try:
        import gi

        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11

        if isinstance(surface, GdkX11.X11Surface):
            xid = surface.get_xid()
            if xid:
                return f"x11:{xid:x}"
    except Exception:
        pass
    return ""


def export_gtk_parent_window_handle(
    window: Any,
    callback: Callable[[str, Callable[[], None]], None],
) -> None:
    """Resolve an xdg-desktop-portal parent_window handle for a GTK4 window.

    Invokes ``callback(handle_str, cleanup_fn)`` on completion. Never raises.
    """
    noop = lambda: None  # noqa: E731
    if window is None or not hasattr(window, "get_surface"):
        callback("", noop)
        return

    surface = window.get_surface()
    if surface is None:
        callback("", noop)
        return

    if _export_wayland_parent_handle(surface, callback, noop):
        return

    callback(_export_x11_parent_handle(surface), noop)
