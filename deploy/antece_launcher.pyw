"""
绝区零一条龙 antece版 启动器。

桌面快捷方式用 .venv\\Scripts\\python.exe 运行本文件（快捷方式设为最小化，启动后马上隐藏黑框）。
不用 pythonw.exe：uv 装的 Python 没有签名，Windows「智能应用控制」从 2026-11-24 起拦截 pythonw.exe
（python.exe 还能运行）。界面也用 python.exe 加 CREATE_NO_WINDOW 启动，不弹黑框。
步骤：
0. 不是管理员就弹 UAC，以管理员身份重新运行（游戏是管理员进程，一条龙不是管理员就点不动游戏）。
1. 在 main 分支、没有未提交的改动时，从 antece1/zzz-onedragon-antece-version 拉取最新代码（只快进，不覆盖本地改动）。
2. 代码更新里 pyproject.toml / uv.lock 有变化时，用 uv 同步依赖。
3. 当天还没刷新过体力计划时，先读 HoYoLAB 的等级和电量，再重新生成体力计划。
4. 启动一条龙界面。

每一步写日志到 .log/antece_launcher.log；更新失败不影响启动，启动失败弹窗提示。
"""
import ctypes
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT: Path = Path(__file__).resolve().parent.parent
ANTECE_REPO: str = 'https://github.com/antece1/zzz-onedragon-antece-version.git'
BRANCH: str = 'main'
LOG_PATH: Path = ROOT / '.log' / 'antece_launcher.log'
NO_WINDOW: int = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
TITLE: str = '绝区零一条龙 antece版'
PLANNER_DAILY: Path = ROOT / 'config' / 'planner' / 'daily'


def log(msg: str) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open('a', encoding='utf-8') as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


def run(cmd: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding='utf-8',
                          errors='replace', timeout=timeout, creationflags=NO_WINDOW)


def update_code() -> bool:
    """
    从 antece1/zzz-onedragon-antece-version 快进到最新代码
    :return: 依赖文件是否有变化
    """
    git = shutil.which('git')
    if git is None or not (ROOT / '.git').exists():
        log('找不到 git 或不是 git 仓库，跳过更新')
        return False
    branch = run([git, 'rev-parse', '--abbrev-ref', 'HEAD']).stdout.strip()
    if branch != BRANCH:
        log(f'当前在 {branch} 分支，不是 {BRANCH}，跳过更新')
        return False
    if run([git, 'status', '--porcelain', '--untracked-files=no']).stdout.strip():
        log('有未提交的改动，跳过更新')
        return False

    old = run([git, 'rev-parse', 'HEAD']).stdout.strip()
    fetch = run([git, 'fetch', ANTECE_REPO, BRANCH], timeout=30)
    if fetch.returncode != 0:
        log(f'拉取失败，用本地代码启动：{fetch.stderr.strip()[-300:]}')
        return False
    merge = run([git, 'merge', '--ff-only', 'FETCH_HEAD'])
    if merge.returncode != 0:
        log(f'无法快进（本地有远程没有的提交），用本地代码启动：{merge.stderr.strip()[-300:]}')
        return False
    new = run([git, 'rev-parse', 'HEAD']).stdout.strip()
    if new == old:
        log(f'已是最新 {new[:8]}')
        return False
    log(f'代码已更新 {old[:8]} -> {new[:8]}')
    changed = run([git, 'diff', '--name-only', old, new]).stdout.split()
    return any(name in ('pyproject.toml', 'uv.lock') for name in changed)


def find_uv() -> str | None:
    """uv 可能不在 pythonw 的 PATH 里，再看 winget 和官方安装脚本的默认位置"""
    candidates = [
        shutil.which('uv'),
        str(Path(os.environ.get('LOCALAPPDATA', '')) / 'Microsoft' / 'WinGet' / 'Links' / 'uv.exe'),
        str(Path.home() / '.local' / 'bin' / 'uv.exe'),
    ]
    return next((c for c in candidates if c and Path(c).exists()), None)


def sync_deps() -> None:
    uv = find_uv()
    if uv is None:
        log('依赖有变化，但找不到 uv，请在项目目录手动运行 uv sync')
        return
    # --inexact：不卸载手动装的可选依赖（如虚拟手柄）
    result = run([uv, 'sync', '--frozen', '--inexact', '--python', sys.executable], timeout=900)
    log('依赖已同步' if result.returncode == 0 else f'依赖同步失败：{result.stderr.strip()[-500:]}')


def console_python() -> str:
    """同一个 venv 里的 python.exe（pythonw.exe 会被智能应用控制拦截）"""
    python = Path(sys.executable).with_name('python.exe')
    return str(python if python.exists() else sys.executable)


def hide_own_console() -> None:
    """用 python.exe 运行时会带一个黑框，马上藏起来"""
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
    except Exception:  # noqa: BLE001 藏不掉也不影响启动
        pass


def is_first_launcher() -> bool:
    """
    刷新计划要等几十秒，这期间再点一次快捷方式不该重复刷新、打开两个界面。
    互斥量不主动释放，随本进程退出自动消失。
    """
    create_mutex = ctypes.windll.kernel32.CreateMutexW
    create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    create_mutex.restype = ctypes.c_void_p
    create_mutex(None, 0, 'antece_onedragon_launcher')
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def is_gui_running() -> bool:
    """一条龙界面或命令行运行是否已经开着"""
    import psutil
    for proc in psutil.process_iter(['cmdline']):
        cmd = ' '.join(proc.info['cmdline'] or []).replace('/', '\\').lower()
        if str(ROOT).lower() in cmd and ('gui\\app.py' in cmd or 'zzz_application_launcher' in cmd):
            return True
    return False


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def show_tip(text: str, seconds: int) -> None:
    """弹一个到时间自动关掉的提示，不等用户点"""
    threading.Thread(target=lambda: ctypes.windll.user32.MessageBoxTimeoutW(
        None, text, TITLE, 0x40, 0, seconds * 1000), daemon=True).start()


def refresh_plan() -> None:
    """当天第一次打开时刷新体力计划；早上的计划任务已经刷新过就跳过。"""
    if not read_json(PLANNER_DAILY / 'config.json').get('enabled', True):
        log('每日计划已停用，不刷新体力计划')
        return
    if read_json(PLANNER_DAILY / 'ledger.json').get('pushed_on') == dt.date.today().isoformat():
        log('今天已经刷新过体力计划')
        return
    if is_gui_running():
        # 已打开的界面把旧计划放在内存里，运行时会写回文件，这时刷新会被盖掉
        log('一条龙已经在运行，这次不刷新体力计划')
        return
    show_tip('正在读取最新等级和电量，更新今天的体力计划。\n大约半分钟后会自动打开一条龙，不用再点。', 30)
    tools = ROOT / 'tools' / 'planner'
    try:
        sync = run([console_python(), '-I', str(tools / 'hoyolab_sync.py'), '--no-push'], timeout=120)
        log('已读取 HoYoLAB' if sync.returncode == 0 else f'读取 HoYoLAB 失败，用上次的等级排计划：{sync.stdout.strip()[-300:]}')
    except subprocess.TimeoutExpired:
        log('读取 HoYoLAB 超时，用上次的等级排计划')
    push = run([console_python(), '-I', str(tools / 'push_plan.py')], timeout=60)
    if push.returncode == 0:
        log('体力计划已刷新：\n' + push.stdout.strip())
    else:
        log(f'体力计划刷新失败，沿用原来的计划：{push.stderr.strip()[-500:]}')


def start_gui() -> None:
    env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'))
    # CREATE_NO_WINDOW：python.exe 不弹黑框，界面窗口照常显示
    subprocess.Popen([console_python(), str(ROOT / 'src' / 'zzz_od' / 'gui' / 'app.py')], cwd=ROOT, env=env,
                     creationflags=NO_WINDOW)
    log('已启动一条龙界面')


def ensure_admin() -> bool:
    """
    游戏 ZenlessZoneZero.exe 只能以管理员身份运行。一条龙不是管理员时，Windows 会丢掉它发给游戏的点击和按键，
    截图也只能退回到复制屏幕像素（游戏被别的窗口挡住时就截不到游戏）。
    和官方 OneDragon-Launcher.exe 一样：不是管理员就弹 UAC，以管理员身份重新运行本文件，之后启动的界面也是管理员。
    :return: 已是管理员返回 True；否则已请求重新运行（或被拒绝），返回 False，调用方直接退出
    """
    if ctypes.windll.shell32.IsUserAnAdmin():
        return True
    shell_execute = ctypes.windll.shell32.ShellExecuteW
    shell_execute.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                              ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int]
    shell_execute.restype = ctypes.c_void_p
    # 以管理员重新运行时用 python.exe 并隐藏窗口（SW_HIDE），不弹黑框
    rc = shell_execute(None, 'runas', console_python(), f'"{Path(__file__).resolve()}"', str(ROOT), 0) or 0
    if rc <= 32:  # 返回值不大于 32 表示失败；在 UAC 里点了「否」是 5
        log(f'没有获得管理员权限（ShellExecuteW 返回 {rc}），不启动')
        ctypes.windll.user32.MessageBoxW(
            None, '游戏以管理员身份运行，一条龙也需要管理员权限才能点击游戏。\n请重新打开，并在弹出的提示里选「是」。',
            '绝区零一条龙 antece版', 0x30)
    else:
        log('不是管理员，已请求以管理员身份重新启动')
    return False


def main() -> None:
    hide_own_console()
    if not ensure_admin():
        return
    if not is_first_launcher():
        log('启动器已经在运行，这次不重复启动')
        return
    log(f'---- 启动 antece版（{ROOT}，管理员）')
    try:
        if update_code():
            sync_deps()
    except Exception:
        log('更新出错，用本地代码启动：\n' + traceback.format_exc())
    try:
        refresh_plan()
    except Exception:
        log('刷新体力计划出错，沿用原来的计划：\n' + traceback.format_exc())
    try:
        start_gui()
    except Exception:
        log('启动失败：\n' + traceback.format_exc())
        ctypes.windll.user32.MessageBoxW(None, f'启动失败，详情见\n{LOG_PATH}', '绝区零一条龙 antece版', 0x10)


if __name__ == '__main__':
    main()
