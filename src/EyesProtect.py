"""
带图形界面的自动锁屏工具（Windows 专用），使用 PyQt6 构建 GUI。

功能：
- 可设置“使用时长（分钟）”
- 实时显示当前阶段与锁屏倒数
- 支持每日累计上限
- 到达使用时长或每日上限后自动调用 Windows 锁屏（LockWorkStation）
"""

from __future__ import annotations

import atexit
import ctypes
import json
import os
import sys
import time
from datetime import date
from typing import Optional

from winreg import (
    CloseKey,
    HKEY_CURRENT_USER,
    KEY_READ,
    KEY_WRITE,
    OpenKey,
    QueryValueEx,
    REG_SZ,
    SetValueEx,
)

from PyQt6 import QtCore, QtGui, QtWidgets

_MUTEX_HANDLE: Optional[int] = None

# 配置文件路径（优先使用可执行文件所在目录，否则使用脚本所在目录）
if getattr(sys, "frozen", False):
    # 打包后的 exe 文件
    # 单文件模式：资源文件在临时目录（sys._MEIPASS）
    # 目录模式：资源文件在 exe 所在目录
    if hasattr(sys, "_MEIPASS"):
        # 单文件模式：资源文件在临时目录
        resource_dir = sys._MEIPASS
        base_dir = os.path.dirname(sys.executable)
    else:
        # 目录模式：资源文件在 exe 所在目录
        base_dir = os.path.dirname(sys.executable)
        resource_dir = base_dir
else:
    # 脚本文件
    base_dir = os.path.dirname(os.path.abspath(__file__))
    resource_dir = base_dir
CONFIG_FILE = os.path.join(base_dir, "EyesProtect_config.json")


def ensure_single_instance() -> bool:
    """通过系统互斥量避免重复启动。"""
    global _MUTEX_HANDLE

    if not sys.platform.startswith("win"):
        return True

    handle = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\EyesProtectGUI_Mutex")
    if handle == 0:
        return True  # 创建失败时不阻止启动

    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        ctypes.windll.user32.MessageBoxW(
            None,
            "程序已在运行，请勿重复启动。",
            "EyesProtect",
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


def lock_workstation() -> bool:
    """调用 Windows API 锁定工作站。仅在 Windows 上有效。

    返回是否调用成功（或至少已尝试调用）。
    """
    if not sys.platform.startswith("win"):
        return False

    try:
        result = ctypes.windll.user32.LockWorkStation()
        if result == 0:
            raise OSError("调用 LockWorkStation 失败")
        return True
    except Exception:
        return False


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


def save_config(
    usage_minutes: float,
    limit_hours: float,
    daily_used_seconds: int | None = None,
    daily_date: str | None = None,
    autostart: bool | None = None,
) -> None:
    """保存设置到配置文件。"""
    try:
        config: dict[str, object] = {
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


class EyesProtectWindow(QtWidgets.QWidget):
    """基于 PyQt6 的 EyesProtect 主窗口。"""

    def __init__(self) -> None:
        super().__init__()

        # 应用标题
        self.setWindowTitle("EyesProtect")
        # 设置窗口图标（优先从资源目录查找，如果不存在则从 base_dir 查找）
        icon_path = os.path.join(resource_dir, "EyesProtect.ico")
        if not os.path.exists(icon_path):
            icon_path = os.path.join(base_dir, "EyesProtect.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QtGui.QIcon(icon_path))
        self.resize(420, 320)

        # 加载保存的设置
        config = load_config()

        # 状态变量
        self.usage_total_seconds = int(config["usage_minutes"] * 60)
        self.remaining_seconds = self.usage_total_seconds
        self.phase = "stopped"  # "usage" 或 "stopped/其他"
        self.running = False

        # 从配置恢复累计信息
        self.daily_used_seconds = config.get("daily_used_seconds", 0)
        saved_date_str = config.get("daily_date", date.today().isoformat())
        try:
            self.daily_date = date.fromisoformat(saved_date_str)
        except (ValueError, AttributeError):
            self.daily_date = date.today()
        self.daily_limit_seconds = int(config["limit_hours"] * 3600)  # 每日累计上限（秒）

        self._was_locked = False  # 上次检测时的锁定状态
        self._last_save_time = 0  # 上次保存累计时长的时间戳（秒）

        # 定时器：计时用
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        # 定时器：检测解锁状态用
        self._unlock_timer = QtCore.QTimer(self)
        self._unlock_timer.setInterval(1000)
        self._unlock_timer.timeout.connect(self._check_unlock_status)

        self._build_ui(config)
        self._update_status_labels()
        # 根据内容自动调整为“最小合适尺寸”，并固定窗口大小
        self.adjustSize()
        self.setFixedSize(self.sizeHint())

        # 启动解锁检测
        if sys.platform.startswith("win"):
            self._was_locked = is_workstation_locked()
            self._unlock_timer.start()

        # 应用自启动设置（确保注册表与配置同步）
        self._apply_autostart_setting(config.get("autostart", False))

        # 初次启动时自动开始计时（延迟执行，确保 UI 已完全初始化）
        QtCore.QTimer.singleShot(200, self.start)

    # ----------------- UI 搭建 ----------------- #

    def _build_ui(self, config: dict) -> None:
        """构建界面，使用纯色背景，不再加载背景图片。"""

        main_layout = QtWidgets.QVBoxLayout(self)
        # 整体留白进一步缩小，让界面更紧凑
        main_layout.setContentsMargins(24, 24, 24, 24)
        main_layout.setSpacing(14)

        # 统一浅色背景，不再使用任何背景图片
        self.setStyleSheet(
            """
            QWidget {
                background-color: #f5f2e9;
            }
            """
        )

        # 半透明主面板
        panel = QtWidgets.QFrame()
        panel.setObjectName("panel")
        # 与整体背景基本一致，仅保留轻微圆角，让内容区域更集中
        panel.setStyleSheet(
            """
            QFrame#panel {
                background-color: #f5f2e9;
                border-radius: 10px;
            }
            """
        )
        panel_layout = QtWidgets.QVBoxLayout(panel)
        # 面板内部也稍微收紧
        panel_layout.setContentsMargins(20, 18, 20, 18)
        panel_layout.setSpacing(12)

        # 第一行：使用时长（分钟）
        usage_layout = QtWidgets.QHBoxLayout()
        lbl_usage = QtWidgets.QLabel("使用时长（分钟）：")
        font_label = QtGui.QFont("Microsoft YaHei", 12, QtGui.QFont.Weight.Normal)
        lbl_usage.setFont(font_label)
        lbl_usage.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        lbl_usage.setFixedWidth(170)
        lbl_usage.setStyleSheet("color: #000000;")

        self.usage_edit = QtWidgets.QLineEdit()
        # 稍微增高一点，让数字上下都有留白
        self.usage_edit.setFixedSize(120, 34)
        self.usage_edit.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.usage_edit.setFont(QtGui.QFont("Microsoft YaHei", 12))
        self.usage_edit.setStyleSheet(
            """
            QLineEdit {
                color: #000000;
                background-color: rgba(255, 255, 255, 230);
                border: 1px solid #b0a58a;
                border-radius: 4px;
                padding-top: 2px;
                padding-bottom: 2px;
            }
            QLineEdit:focus {
                border: 1px solid #0078d4;
            }
            """
        )
        usage_value = config["usage_minutes"]
        self.usage_edit.setText(str(int(usage_value)) if usage_value == int(usage_value) else str(usage_value))

        # 整行整体居中：左右都加伸缩项
        usage_layout.addStretch(1)
        usage_layout.addWidget(lbl_usage)
        usage_layout.addWidget(self.usage_edit)
        usage_layout.addStretch(1)

        # 第二行：每日上限（小时）
        limit_layout = QtWidgets.QHBoxLayout()
        lbl_limit = QtWidgets.QLabel("每日上限（小时）：")
        lbl_limit.setFont(font_label)
        lbl_limit.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        lbl_limit.setFixedWidth(170)
        lbl_limit.setStyleSheet("color: #000000;")

        self.limit_edit = QtWidgets.QLineEdit()
        self.limit_edit.setFixedSize(120, 34)
        self.limit_edit.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.limit_edit.setFont(QtGui.QFont("Microsoft YaHei", 12))
        # 单独设置一次，避免未来修改其中一个时互相影响
        self.limit_edit.setStyleSheet(
            """
            QLineEdit {
                color: #000000;
                background-color: rgba(255, 255, 255, 230);
                border: 1px solid #b0a58a;
                border-radius: 4px;
                padding-top: 2px;
                padding-bottom: 2px;
            }
            QLineEdit:focus {
                border: 1px solid #0078d4;
            }
            """
        )
        limit_value = config["limit_hours"]
        self.limit_edit.setText(str(int(limit_value)) if limit_value == int(limit_value) else str(limit_value))
        # 同样整体居中
        limit_layout.addStretch(1)
        limit_layout.addWidget(lbl_limit)
        limit_layout.addWidget(self.limit_edit)
        limit_layout.addStretch(1)

        # 中部大文字：锁屏倒数
        # 使用一个容器来整体居中显示
        remaining_container = QtWidgets.QWidget()
        remaining_layout = QtWidgets.QHBoxLayout(remaining_container)
        remaining_layout.setContentsMargins(0, 0, 0, 0)
        remaining_layout.setSpacing(8)
        
        lbl_remain_text = QtWidgets.QLabel("锁屏倒数：")
        lbl_remain_text.setFont(QtGui.QFont("Microsoft YaHei", 26, QtGui.QFont.Weight.Bold))
        lbl_remain_text.setStyleSheet("color: #0066cc;")

        self.remaining_label = QtWidgets.QLabel("00:00")
        self.remaining_label.setFont(QtGui.QFont("Microsoft YaHei", 30, QtGui.QFont.Weight.Bold))
        self.remaining_label.setStyleSheet("color: #0066cc;")

        remaining_layout.addWidget(lbl_remain_text)
        remaining_layout.addWidget(self.remaining_label)
        
        # 外层布局，让整个容器居中
        remaining_outer_layout = QtWidgets.QHBoxLayout()
        remaining_outer_layout.addStretch(1)
        remaining_outer_layout.addWidget(remaining_container)
        remaining_outer_layout.addStretch(1)

        # 今日累计：左对齐的整行文本
        self.daily_label = QtWidgets.QLabel("今日累计：00:00:00 / 04:00:00")
        # 改为整体居中显示，并为上下留出一点内边距防止文字被遮挡
        self.daily_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        # 稍微减小字号，并增加上下内边距，避免被边框“吃掉”
        self.daily_label.setFont(QtGui.QFont("Microsoft YaHei", 11))
        self.daily_label.setStyleSheet("color: #555555;")
        # 增加内边距，确保数字不会被遮挡（左、上、右、下）
        self.daily_label.setContentsMargins(10, 8, 10, 12)
        # 设置最小宽度，确保有足够空间显示完整的时间
        self.daily_label.setMinimumWidth(280)
        # 设置最小高度，确保有足够垂直空间
        self.daily_label.setMinimumHeight(35)

        # 自启动选项：整体居中，字体颜色改为黑色
        autostart_layout = QtWidgets.QHBoxLayout()
        self.autostart_check = QtWidgets.QCheckBox("开机自启动")
        self.autostart_check.setFont(QtGui.QFont("Microsoft YaHei", 12))
        # 文本与复选框整体使用黑色主题
        self.autostart_check.setStyleSheet(
            """
            QCheckBox {
                color: #000000;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border: 1px solid #555555;
                background-color: #ffffff;
            }
            QCheckBox::indicator:checked {
                border: 1px solid #0078d4;
                background-color: #0078d4;
            }
            """
        )
        self.autostart_check.setChecked(config.get("autostart", False))
        autostart_layout.addStretch(1)
        autostart_layout.addWidget(self.autostart_check)
        autostart_layout.addStretch(1)

        # 底部按钮：仿水墨毛笔风格
        btn_layout = QtWidgets.QHBoxLayout()
        btn_layout.setSpacing(32)
        btn_layout.addStretch(1)

        self.start_btn = QtWidgets.QPushButton("开始")
        self.stop_btn = QtWidgets.QPushButton("停止")
        for btn in (self.start_btn, self.stop_btn):
            btn.setFixedSize(130, 46)
            btn.setFont(QtGui.QFont("Microsoft YaHei", 18, QtGui.QFont.Weight.Bold))
            btn.setStyleSheet(
                """
                QPushButton {
                    color: #222222;
                    font-size: 18px;
                    font-weight: bold;
                    background-color: qlineargradient(
                        x1:0, y1:0, x2:0, y2:1,
                        stop:0 #f6f6f6, stop:1 #d0c7b8
                    );
                    border: 2px solid #5a5a5a;
                    border-radius: 22px;
                }
                QPushButton:hover {
                    background-color: qlineargradient(
                        x1:0, y1:0, x2:0, y2:1,
                        stop:0 #ffffff, stop:1 #e0d7c8
                    );
                }
                QPushButton:pressed {
                    background-color: qlineargradient(
                        x1:0, y1:0, x2:0, y2:1,
                        stop:0 #e0d7c8, stop:1 #c0b7a8
                    );
                }
                """
            )

        btn_layout.addWidget(self.start_btn)
        btn_layout.addWidget(self.stop_btn)
        btn_layout.addStretch(1)

        # 组装 panel
        panel_layout.addLayout(usage_layout)
        panel_layout.addLayout(limit_layout)
        panel_layout.addSpacing(8)
        panel_layout.addLayout(remaining_outer_layout)
        panel_layout.addWidget(self.daily_label)
        panel_layout.addSpacing(10)
        panel_layout.addLayout(autostart_layout)
        panel_layout.addSpacing(12)
        panel_layout.addLayout(btn_layout)

        main_layout.addStretch(1)
        main_layout.addWidget(panel)
        main_layout.addStretch(1)

        # 绑定信号
        self.start_btn.clicked.connect(self.start)
        self.stop_btn.clicked.connect(self.stop)
        self.autostart_check.toggled.connect(self._on_autostart_changed)
        self.usage_edit.editingFinished.connect(self._auto_save_config)
        self.limit_edit.editingFinished.connect(self._auto_save_config)
        self.usage_edit.returnPressed.connect(self.start)
        self.limit_edit.returnPressed.connect(self.start)

    # ----------------- 状态与配置 ----------------- #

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
            usage_minutes = float(self.usage_edit.text())
            limit_hours = float(self.limit_edit.text())
        except ValueError:
            return

        save_config(
            usage_minutes,
            limit_hours,
            self.daily_used_seconds,
            self.daily_date.isoformat(),
            self.autostart_check.isChecked(),
        )

    def _auto_save_config(self) -> None:
        """在输入框编辑结束时自动保存配置。"""
        try:
            usage_minutes = float(self.usage_edit.text())
            limit_hours = float(self.limit_edit.text())
            if usage_minutes <= 0.0 or limit_hours <= 0.0:
                return
        except ValueError:
            return

        save_config(
            usage_minutes,
            limit_hours,
            self.daily_used_seconds,
            self.daily_date.isoformat(),
            self.autostart_check.isChecked(),
        )

    def _read_settings(self) -> bool:
        """从输入框读取设置（支持小数），转换为秒。返回是否成功。"""
        try:
            usage_minutes = float(self.usage_edit.text())
            if usage_minutes <= 0.0:
                raise ValueError()
            limit_hours = float(self.limit_edit.text())
            if limit_hours <= 0.0:
                raise ValueError()
        except ValueError:
            QtWidgets.QMessageBox.critical(
                self,
                "参数错误",
                '请在“使用时长”和“每日上限”中输入大于 0 的数字（可为小数）。',
            )
            return False

        # 将分钟转换为秒，向下取整到秒
        self.usage_total_seconds = int(usage_minutes * 60)
        # 将小时转换为秒，向下取整到秒
        self.daily_limit_seconds = int(limit_hours * 3600)

        save_config(
            usage_minutes,
            limit_hours,
            self.daily_used_seconds,
            self.daily_date.isoformat(),
            self.autostart_check.isChecked(),
        )
        return True

    def _update_status_labels(self) -> None:
        self._reset_daily_usage_if_needed()

        self.remaining_label.setText(format_duration(self.remaining_seconds))
        daily_used = format_hms(self.daily_used_seconds)
        daily_limit = format_hms(self.daily_limit_seconds)
        self.daily_label.setText(f"今日累计：{daily_used} / {daily_limit}")

    # ----------------- 自启动 ----------------- #

    def _apply_autostart_setting(self, enabled: bool) -> None:
        """应用自启动设置，确保注册表与配置同步。"""
        if sys.platform.startswith("win"):
            current_state = is_autostart_enabled()
            if current_state != enabled:
                set_autostart(enabled)

    @QtCore.pyqtSlot(bool)
    def _on_autostart_changed(self, enabled: bool) -> None:
        """自启动选项改变时的处理。"""
        success = set_autostart(enabled)
        if success:
            self._auto_save_config()
            return

        # 如果设置失败，恢复复选框状态
        self.autostart_check.blockSignals(True)
        self.autostart_check.setChecked(not enabled)
        self.autostart_check.blockSignals(False)
        QtWidgets.QMessageBox.critical(
            self,
            "设置失败",
            "无法设置开机自启动，请检查是否有管理员权限。",
        )

    # ----------------- 计时与锁屏 ----------------- #

    @QtCore.pyqtSlot()
    def start(self) -> None:
        if self.running:
            return
        if not self._read_settings():
            return

        self._reset_daily_usage_if_needed()
        if self.daily_used_seconds >= self.daily_limit_seconds:
            limit_text = format_hms(self.daily_limit_seconds)
            QtWidgets.QMessageBox.information(
                self,
                "已达上限",
                f"<span style='color:#000000;'>今日屏幕使用已达 {limit_text}，请明日再使用。</span>",
            )
            return

        self.running = True
        self.phase = "usage"
        self.remaining_seconds = self.usage_total_seconds
        self._last_save_time = int(time.time())
        self._update_status_labels()

        # 禁用输入框，避免运行中被误改
        self.usage_edit.setEnabled(False)
        self.limit_edit.setEnabled(False)

        self._timer.start()

    @QtCore.pyqtSlot()
    def stop(self) -> None:
        self.running = False
        self._timer.stop()

        # 恢复可编辑
        self.usage_edit.setEnabled(True)
        self.limit_edit.setEnabled(True)

        self.phase = "stopped"
        self._update_status_labels()

    @QtCore.pyqtSlot()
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
                    self._timer.stop()
                    self._update_status_labels()
                    limit_text = format_hms(self.daily_limit_seconds)
                    QtWidgets.QMessageBox.information(
                        self,
                        "已达上限",
                        f"<span style='color:#000000;'>今日累计已达 {limit_text}，自动锁屏并停止计时。</span>",
                    )
                    if not lock_workstation():
                        QtWidgets.QMessageBox.critical(
                            self,
                            "锁屏失败",
                            "调用系统锁屏失败，请检查系统设置。",
                        )
                    # 保存累计时长
                    self._save_daily_usage()
                    # 恢复输入框可编辑，待次日使用
                    self.usage_edit.setEnabled(True)
                    self.limit_edit.setEnabled(True)
                    return

            self._update_status_labels()
            return

        # 当前阶段结束
        if self.phase == "usage":
            # 使用阶段结束时仅触发一次锁屏，并停止计时
            self.running = False
            self.phase = "stopped"
            self._timer.stop()
            self._update_status_labels()
            if not lock_workstation():
                QtWidgets.QMessageBox.critical(
                    self,
                    "锁屏失败",
                    "调用系统锁屏失败，请检查系统设置。",
                )
            # 恢复输入框可编辑，方便下次修改
            self.usage_edit.setEnabled(True)
            self.limit_edit.setEnabled(True)

    # ----------------- 解锁检测 ----------------- #

    @QtCore.pyqtSlot()
    def _check_unlock_status(self) -> None:
        """检测系统解锁状态：从锁定变为解锁且未在计时时，自动开始计时。"""
        if not sys.platform.startswith("win"):
            return
        try:
            current_locked = is_workstation_locked()
            if self._was_locked and not current_locked and not self.running:
                self.start()
            self._was_locked = current_locked
        except Exception:  # noqa: BLE001
            # 忽略检测错误
            pass

    # ----------------- 关闭事件 ----------------- #

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:  # noqa: N802
        """窗口关闭前保存状态并停止定时器。"""
        self.running = False
        self._timer.stop()
        self._unlock_timer.stop()
        self._save_daily_usage()
        super().closeEvent(event)


def main() -> None:
    if not ensure_single_instance():
        return

    atexit.register(release_single_instance)

    app = QtWidgets.QApplication(sys.argv)
    # 统一设置提示窗口（QMessageBox）中的文字与按钮为黑色
    app.setStyleSheet(
        """
        QMessageBox {
            color: #000000;
        }
        QMessageBox QPushButton {
            color: #000000;
        }
        QMessageBox QPushButton:disabled {
            color: #888888;
        }
        """
    )
    # 设置应用级别图标（任务栏、对话框等）
    # 优先从资源目录查找，如果不存在则从 base_dir 查找
    icon_path = os.path.join(resource_dir, "EyesProtect.ico")
    if not os.path.exists(icon_path):
        icon_path = os.path.join(base_dir, "EyesProtect.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QtGui.QIcon(icon_path))
    window = EyesProtectWindow()
    window.show()

    try:
        sys.exit(app.exec())
    except Exception as exc:  # noqa: BLE001
        import traceback

        print(f"Error: {exc}")
        traceback.print_exc()


if __name__ == "__main__":
    main()
