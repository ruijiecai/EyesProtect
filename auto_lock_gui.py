"""
带图形界面的自动锁屏工具（Windows 专用）。

功能：
- 可设置“使用时长（分钟）”
- 实时显示当前阶段与剩余时间
- 到达使用时长后自动调用 Windows 锁屏（LockWorkStation）
"""

import atexit
import ctypes
import json
import os
import sys
import threading
import time
import tkinter as tk
from datetime import date
from tkinter import messagebox
from winreg import OpenKey, SetValueEx, QueryValueEx, CloseKey, HKEY_CURRENT_USER, KEY_READ, KEY_WRITE, REG_SZ
_MUTEX_HANDLE: int | None = None

# 配置文件路径（优先使用可执行文件所在目录，否则使用脚本所在目录）
if getattr(sys, "frozen", False):
    # 打包后的 exe 文件
    base_dir = os.path.dirname(sys.executable)
else:
    # 脚本文件
    base_dir = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(base_dir, "autolock_config.json")


def ensure_single_instance() -> bool:
    """通过系统互斥量避免重复启动。"""
    global _MUTEX_HANDLE

    if not sys.platform.startswith("win"):
        return True

    handle = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\AutoLockGUI_Mutex")
    if handle == 0:
        return True  # 创建失败时不阻止启动

    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        ctypes.windll.user32.MessageBoxW(
            None,
            "程序已在运行，请勿重复启动。",
            "AutoLock",
            0x00000010,  # MB_ICONHAND
        )
        return False

    _MUTEX_HANDLE = handle
    return True


def release_single_instance() -> None:
    """释放互斥量句柄。"""
    global _MUTEX_HANDLE

    if _MUTEX_HANDLE:
        ctypes.windll.kernel32.CloseHandle(_MUTEX_HANDLE)
        _MUTEX_HANDLE = None


def lock_workstation() -> None:
    """调用 Windows API 锁定工作站。仅在 Windows 上有效。"""
    if not sys.platform.startswith("win"):
        messagebox.showerror("错误", "当前平台不支持锁屏调用，仅支持 Windows。")
        return

    try:
        result = ctypes.windll.user32.LockWorkStation()
        if result == 0:
            raise OSError("调用 LockWorkStation 失败")
    except Exception as exc:  # noqa: BLE001
        messagebox.showerror("锁屏失败", f"调用系统锁屏失败：{exc}")


def format_duration(seconds: int) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes:02d}:{secs:02d}"


def format_hms(seconds: int) -> str:
    """将秒格式化为 HH:MM:SS。"""
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"



def load_config() -> dict:
    """从配置文件加载设置，如果文件不存在则返回默认值。"""
    today = date.today().isoformat()
    default_config = {
        "usage_minutes": 20.0,
        "limit_hours": 4.0,
        "daily_used_seconds": 0,
        "daily_date": today,
        "autostart": False,
    }
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                config = json.load(f)
                # 验证配置值的有效性
                if "usage_minutes" in config and config["usage_minutes"] > 0:
                    default_config["usage_minutes"] = float(config["usage_minutes"])
                if "limit_hours" in config and config["limit_hours"] > 0:
                    default_config["limit_hours"] = float(config["limit_hours"])
                # 加载自启动设置
                if "autostart" in config:
                    default_config["autostart"] = bool(config["autostart"])
                # 加载累计时长和日期
                if "daily_date" in config:
                    saved_date = config["daily_date"]
                    if saved_date == today:
                        # 如果是今天，恢复累计时长
                        if "daily_used_seconds" in config and config["daily_used_seconds"] >= 0:
                            default_config["daily_used_seconds"] = int(config["daily_used_seconds"])
                            default_config["daily_date"] = saved_date
                    else:
                        # 如果是新的一天，重置累计时长
                        default_config["daily_used_seconds"] = 0
                        default_config["daily_date"] = today
    except Exception:  # noqa: BLE001
        pass  # 出错时使用默认值
    return default_config


def save_config(usage_minutes: float, limit_hours: float, daily_used_seconds: int = None, daily_date: str = None, autostart: bool = None) -> None:
    """保存设置到配置文件。"""
    try:
        config = {
            "usage_minutes": usage_minutes,
            "limit_hours": limit_hours,
        }
        # 如果提供了累计信息，也保存
        if daily_used_seconds is not None:
            config["daily_used_seconds"] = daily_used_seconds
        if daily_date is not None:
            config["daily_date"] = daily_date
        if autostart is not None:
            config["autostart"] = autostart
        
        # 读取现有配置，保留未提供的配置项
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    existing_config = json.load(f)
                    if "daily_used_seconds" not in config and "daily_used_seconds" in existing_config:
                        config["daily_used_seconds"] = existing_config["daily_used_seconds"]
                    if "daily_date" not in config and "daily_date" in existing_config:
                        config["daily_date"] = existing_config["daily_date"]
                    if "autostart" not in config and "autostart" in existing_config:
                        config["autostart"] = existing_config["autostart"]
            except Exception:  # noqa: BLE001
                pass
        
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
    except Exception:  # noqa: BLE001
        pass  # 保存失败时忽略错误


# 自启动注册表路径
AUTOSTART_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "EyesProtcet"


def get_exe_path() -> str:
    """获取可执行文件的完整路径。"""
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.abspath(__file__)


def is_autostart_enabled() -> bool:
    """检查是否已设置开机自启动。"""
    if not sys.platform.startswith("win"):
        return False
    try:
        key = OpenKey(HKEY_CURRENT_USER, AUTOSTART_KEY_PATH, 0, KEY_READ)
        try:
            QueryValueEx(key, AUTOSTART_VALUE_NAME)
            CloseKey(key)
            return True
        except FileNotFoundError:
            CloseKey(key)
            return False
    except Exception:  # noqa: BLE001
        return False


def set_autostart(enabled: bool) -> bool:
    """设置或取消开机自启动。返回是否成功。"""
    if not sys.platform.startswith("win"):
        return False
    try:
        key = OpenKey(HKEY_CURRENT_USER, AUTOSTART_KEY_PATH, 0, KEY_WRITE)
        if enabled:
            exe_path = get_exe_path()
            SetValueEx(key, AUTOSTART_VALUE_NAME, 0, REG_SZ, exe_path)
        else:
            try:
                # 删除注册表项
                from winreg import DeleteValue
                DeleteValue(key, AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass  # 如果不存在则忽略
        CloseKey(key)
        return True
    except Exception:  # noqa: BLE001
        return False


def is_workstation_locked() -> bool:
    """检测 Windows 工作站是否处于锁定状态。"""
    if not sys.platform.startswith("win"):
        return False
    try:
        # 检查桌面窗口是否存在且可见
        desktop_hwnd = ctypes.windll.user32.FindWindowW("Progman", None)
        if desktop_hwnd == 0:
            desktop_hwnd = ctypes.windll.user32.FindWindowW(None, "Program Manager")
        if desktop_hwnd == 0:
            return True  # 找不到桌面窗口，可能已锁定
        
        # 检查桌面窗口是否可见
        is_visible = ctypes.windll.user32.IsWindowVisible(desktop_hwnd)
        if not is_visible:
            return True
        
        # 检查是否有活动窗口（更可靠的检测方法）
        foreground_hwnd = ctypes.windll.user32.GetForegroundWindow()
        if foreground_hwnd == 0:
            return True  # 没有活动窗口，可能已锁定
        
        return False
    except Exception:  # noqa: BLE001
        return False  # 出错时假设未锁定


class AutoLockApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("AutoLock")
        self.resizable(False, False)

        # 加载保存的设置
        config = load_config()

        # 状态变量
        self.usage_total_seconds = int(config["usage_minutes"] * 60)
        self.remaining_seconds = self.usage_total_seconds
        self.phase = "stopped"  # "usage" 或 "stopped/其他"
        self.running = False
        self._timer_id: str | None = None
        # 从配置恢复累计信息
        self.daily_used_seconds = config.get("daily_used_seconds", 0)
        saved_date_str = config.get("daily_date", date.today().isoformat())
        try:
            self.daily_date = date.fromisoformat(saved_date_str)
        except (ValueError, AttributeError):
            self.daily_date = date.today()
        self.daily_limit_seconds = int(config["limit_hours"] * 3600)  # 每日累计上限（秒）
        self._was_locked = False  # 上次检测时的锁定状态
        self._monitor_thread: threading.Thread | None = None
        self._monitor_running = False
        self._last_save_time = 0  # 上次保存累计时长的时间戳（秒）

        self._build_ui(config)
        self._update_status_labels()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        # 回车键快速开始计时
        self.bind("<Return>", self._on_enter_pressed)
        # 启动后台线程检测解锁状态
        self._start_unlock_monitor()
        # 应用自启动设置（确保注册表与配置同步）
        self._apply_autostart_setting(config.get("autostart", False))
        # 初次启动时自动开始计时（延迟执行，确保 UI 已完全初始化）
        self.after(200, self.start)

    def _build_ui(self, config: dict) -> None:
        # 统一内边距、字体
        self.option_add("*Font", ("Segoe UI", 10))
        padding = {"padx": 12, "pady": 6}

        main = tk.Frame(self, padx=6, pady=6)
        main.grid(row=0, column=0, sticky="nsew")
        main.columnconfigure(0, weight=0)
        main.columnconfigure(1, weight=1)

        # 使用时长设置
        tk.Label(main, text="使用时长（分钟）：").grid(row=0, column=0, sticky="e", **padding)
        self.usage_entry = tk.Entry(main, width=10, justify="center")
        self.usage_entry.grid(row=0, column=1, sticky="we", **padding)
        # 使用保存的配置值，如果是整数显示整数，否则显示小数
        usage_value = config["usage_minutes"]
        self.usage_entry.insert(0, str(int(usage_value)) if usage_value == int(usage_value) else str(usage_value))
        # 绑定失去焦点事件，自动保存配置
        self.usage_entry.bind("<FocusOut>", lambda e: self._auto_save_config())

        # 累计上限设置
        tk.Label(main, text="每日上限（小时）：").grid(row=1, column=0, sticky="e", **padding)
        self.limit_entry = tk.Entry(main, width=10, justify="center")
        self.limit_entry.grid(row=1, column=1, sticky="we", **padding)
        # 使用保存的配置值，如果是整数显示整数，否则显示小数
        limit_value = config["limit_hours"]
        self.limit_entry.insert(0, str(int(limit_value)) if limit_value == int(limit_value) else str(limit_value))
        # 绑定失去焦点事件，自动保存配置
        self.limit_entry.bind("<FocusOut>", lambda e: self._auto_save_config())

        # 倒计时
        self.remaining_label = tk.Label(
            main,
            text="剩余时间：00:00",
            font=("Consolas", 18, "bold"),
            fg="#005fb8",
            anchor="center",
        )
        self.remaining_label.grid(row=2, column=0, columnspan=2, sticky="we", **padding)

        # 今日累计
        self.daily_label = tk.Label(
            main,
            text="今日累计：00:00:00 / 04:00:00",
            font=("Segoe UI", 10),
            fg="#444444",
            anchor="w",
        )
        self.daily_label.grid(row=3, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 6))

        # 自启动选项
        self.autostart_var = tk.BooleanVar(value=config.get("autostart", False))
        autostart_check = tk.Checkbutton(
            main,
            text="开机自启动",
            variable=self.autostart_var,
            command=self._on_autostart_changed,
        )
        autostart_check.grid(row=4, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 6))

        # 按钮区域
        btn_frame = tk.Frame(main)
        btn_frame.grid(row=5, column=0, columnspan=2, pady=(4, 4))

        self.start_button = tk.Button(btn_frame, text="开始", width=10, command=self.start)
        self.start_button.pack(side="left", padx=6)

        self.stop_button = tk.Button(btn_frame, text="停止", width=10, command=self.stop)
        self.stop_button.pack(side="left", padx=6)

    def _update_status_labels(self) -> None:
        self._reset_daily_usage_if_needed()

        self.remaining_label.config(
            text=f"剩余时间：{format_duration(self.remaining_seconds)}"
        )
        daily_used = format_hms(self.daily_used_seconds)
        daily_limit = format_hms(self.daily_limit_seconds)
        self.daily_label.config(text=f"今日累计：{daily_used} / {daily_limit}")

    def _on_enter_pressed(self, event=None) -> None:
        """按下回车键时开始计时（若尚未在计时状态）。"""
        self.start()

    def _apply_autostart_setting(self, enabled: bool) -> None:
        """应用自启动设置，确保注册表与配置同步。"""
        if sys.platform.startswith("win"):
            current_state = is_autostart_enabled()
            if current_state != enabled:
                set_autostart(enabled)

    def _on_autostart_changed(self) -> None:
        """自启动选项改变时的处理。"""
        enabled = self.autostart_var.get()
        success = set_autostart(enabled)
        if success:
            # 保存到配置文件
            try:
                usage_minutes = float(self.usage_entry.get())
                limit_hours = float(self.limit_entry.get())
                config_data = {
                    "usage_minutes": usage_minutes,
                    "limit_hours": limit_hours,
                    "autostart": enabled,
                }
                # 保留现有配置中的累计信息
                if os.path.exists(CONFIG_FILE):
                    try:
                        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                            existing_config = json.load(f)
                            if "daily_used_seconds" in existing_config:
                                config_data["daily_used_seconds"] = existing_config["daily_used_seconds"]
                            if "daily_date" in existing_config:
                                config_data["daily_date"] = existing_config["daily_date"]
                    except Exception:  # noqa: BLE001
                        pass
                with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                    json.dump(config_data, f, ensure_ascii=False, indent=2)
            except (ValueError, Exception):  # noqa: BLE001
                pass
        else:
            # 如果设置失败，恢复复选框状态
            self.autostart_var.set(not enabled)
            messagebox.showerror("设置失败", "无法设置开机自启动，请检查是否有管理员权限。")

    def _start_unlock_monitor(self) -> None:
        """启动后台线程，检测系统解锁状态。"""
        if not sys.platform.startswith("win"):
            return
        
        self._was_locked = is_workstation_locked()
        self._monitor_running = True
        
        def monitor_loop():
            while self._monitor_running:
                try:
                    current_locked = is_workstation_locked()
                    # 如果从锁定变为解锁，且当前未在计时，则自动开始
                    if self._was_locked and not current_locked and not self.running:
                        # 在 Tk 主线程中调度，避免线程安全问题
                        self.after(0, self.start)
                    self._was_locked = current_locked
                except Exception:  # noqa: BLE001
                    pass  # 忽略检测错误
                time.sleep(1)  # 每秒检测一次
        
        self._monitor_thread = threading.Thread(target=monitor_loop, daemon=True)
        self._monitor_thread.start()
    
    def _stop_unlock_monitor(self) -> None:
        """停止后台检测线程。"""
        self._monitor_running = False
        if self._monitor_thread and self._monitor_thread.is_alive():
            self._monitor_thread.join(timeout=2)

    def _reset_daily_usage_if_needed(self) -> None:
        """跨天后重置每日累计时长。"""
        today = date.today()
        if today != self.daily_date:
            self.daily_date = today
            self.daily_used_seconds = 0
            # 保存重置后的状态
            self._save_daily_usage()

    def _save_daily_usage(self) -> None:
        """保存累计时长信息到配置文件。"""
        try:
            usage_minutes = float(self.usage_entry.get())
            limit_hours = float(self.limit_entry.get())
            save_config(
                usage_minutes,
                limit_hours,
                self.daily_used_seconds,
                self.daily_date.isoformat(),
                self.autostart_var.get(),
            )
        except (ValueError, AttributeError):
            pass  # 输入无效或日期无效时不保存

    def _auto_save_config(self) -> None:
        """在输入框失去焦点时自动保存配置（如果输入值有效）。"""
        try:
            usage_minutes = float(self.usage_entry.get())
            limit_hours = float(self.limit_entry.get())
            if usage_minutes > 0.0 and limit_hours > 0.0:
                save_config(
                    usage_minutes,
                    limit_hours,
                    self.daily_used_seconds,
                    self.daily_date.isoformat(),
                    self.autostart_var.get(),
                )
        except (ValueError, AttributeError):
            pass  # 输入无效时不保存

    def _read_settings(self) -> bool:
        """从输入框读取设置（支持小数），转换为秒。返回是否成功。"""
        try:
            usage_minutes = float(self.usage_entry.get())
            if usage_minutes <= 0.0:
                raise ValueError()
            limit_hours = float(self.limit_entry.get())
            if limit_hours <= 0.0:
                raise ValueError()
        except ValueError:
            messagebox.showerror(
                "参数错误", '请在"使用时长"和"每日上限"中输入大于 0 的数字（可为小数）。'
            )
            return False

        # 将分钟转换为秒，向下取整到秒
        self.usage_total_seconds = int(usage_minutes * 60)
        # 将小时转换为秒，向下取整到秒
        self.daily_limit_seconds = int(limit_hours * 3600)
        # 保存配置（包括累计信息和自启动设置）
        save_config(
            usage_minutes,
            limit_hours,
            self.daily_used_seconds,
            self.daily_date.isoformat(),
            self.autostart_var.get(),
        )
        return True

    def start(self) -> None:
        if self.running:
            return
        if not self._read_settings():
            return
        self._reset_daily_usage_if_needed()
        if self.daily_used_seconds >= self.daily_limit_seconds:
            limit_text = format_hms(self.daily_limit_seconds)
            messagebox.showinfo("已达上限", f"今日屏幕使用已达 {limit_text}，请明日再使用。")
            return

        self.running = True
        self.phase = "usage"
        self.remaining_seconds = self.usage_total_seconds
        self._last_save_time = int(time.time())  # 初始化保存时间
        self._update_status_labels()

        # 禁用输入框，避免运行中被误改
        self.usage_entry.config(state="disabled")
        self.limit_entry.config(state="disabled")
        self._schedule_tick()

    def stop(self) -> None:
        self.running = False
        if self._timer_id is not None:
            self.after_cancel(self._timer_id)
            self._timer_id = None

        # 恢复可编辑
        self.usage_entry.config(state="normal")
        self.limit_entry.config(state="normal")

        self.phase = "stopped"
        self._update_status_labels()

    def _schedule_tick(self) -> None:
        if self.running:
            self._timer_id = self.after(1000, self._tick)

    def _tick(self) -> None:
        if not self.running:
            return

        self._reset_daily_usage_if_needed()

        if self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            if self.phase == "usage":
                self.daily_used_seconds += 1
                # 每60秒保存一次累计时长，避免频繁写入文件
                current_time = int(time.time())
                if current_time - self._last_save_time >= 60:
                    self._save_daily_usage()
                    self._last_save_time = current_time
                
                if self.daily_used_seconds >= self.daily_limit_seconds:
                    self.running = False
                    self.phase = "limit_reached"
                    self._update_status_labels()
                    limit_text = format_hms(self.daily_limit_seconds)
                    messagebox.showinfo("已达上限", f"今日累计已达 {limit_text}，自动锁屏并停止计时。")
                    lock_workstation()
                    # 保存累计时长
                    self._save_daily_usage()
                    # 恢复输入框可编辑，待次日使用
                    self.usage_entry.config(state="normal")
                    self.limit_entry.config(state="normal")
                    return
            self._update_status_labels()
            self._schedule_tick()
            return

        # 当前阶段结束
        if self.phase == "usage":
            # 使用阶段结束时仅触发一次锁屏，并停止计时
            lock_workstation()
            self.running = False
            self.phase = "stopped"
            self._update_status_labels()
            # 恢复输入框可编辑，方便下次修改
            self.usage_entry.config(state="normal")
            self.limit_entry.config(state="normal")

    def quit_app(self) -> None:
        """完全退出应用。"""
        self.running = False
        if self._timer_id is not None:
            self.after_cancel(self._timer_id)
            self._timer_id = None
        # 退出前保存累计时长
        self._save_daily_usage()
        self._stop_unlock_monitor()
        release_single_instance()
        self.destroy()


def main() -> None:
    if not ensure_single_instance():
        return

    atexit.register(release_single_instance)
    app = AutoLockApp()
    app.mainloop()


if __name__ == "__main__":
    main()


