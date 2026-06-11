"""
audio.py — 单词发音播放模块 (Windows MCI 原生版)
=================================================
核心策略: 抛弃 pygame/playsound，直接调用 Windows 原生 MCI API。

为什么这么做:
  - pygame 在 Python 3.14 上没有预编译 wheel，源码编译超时且不稳定
  - playsound 同样无法在 Python 3.14 上安装
  - 本机是 Windows 系统，拥有最稳定可靠的音频播放手段

技术方案:
  通过 ctypes 调用 winmm.dll 的 mciSendStringW 函数，
  这是 Windows 多媒体控制接口 (MCI)，支持 MP3 播放，
  属于操作系统内置组件，零外部依赖。
"""

from __future__ import annotations

from pathlib import Path
import logging
import sys
import time
import ctypes
import threading
import traceback

logger = logging.getLogger("word_trainer.audio")

# ═════════════════════════════════════════════════════════════════════
#  Windows MCI API 封装 (通过 ctypes 调用 winmm.dll)
# ═════════════════════════════════════════════════════════════════════

_WINMM = ctypes.windll.winmm
_mciSendString = _WINMM.mciSendStringW
_mciSendString.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p,
                           ctypes.c_uint, ctypes.c_void_p]
_mciSendString.restype = ctypes.c_uint

MCI_ALIAS = "word_audio"  # MCI 设备别名，全局唯一


def _mci_command(cmd: str) -> tuple[bool, str]:
    """
    发送 MCI 命令到 Windows 多媒体子系统。

    参数:
        cmd: MCI 命令字符串 (如 'open "path" type mpegvideo alias word_audio')

    返回:
        (成功?, 错误信息)
    """
    err_code = _mciSendString(cmd, None, 0, None)
    if err_code != 0:
        # 尝试获取错误描述
        buf = ctypes.create_unicode_buffer(256)
        _WINMM.mciGetErrorStringW(err_code, buf, 256)
        return False, buf.value
    return True, ""


# ═════════════════════════════════════════════════════════════════════
#  三级路径查找
# ═════════════════════════════════════════════════════════════════════

_SELF = Path(__file__).resolve()
_PATH_LEVEL_1 = _SELF.parent.parent / "audio"
_PATH_LEVEL_2 = Path.cwd() / "audio"
_PATH_LEVEL_3 = Path(r"C:\Users\jammy huang\OneDrive\桌面\words-PC\audio")


def _resolve_audio_dir() -> Path:
    candidates: list[tuple[str, Path]] = [
        ("第1级·祖父级目录",  _PATH_LEVEL_1),
        ("第2级·当前工作目录", _PATH_LEVEL_2),
        ("第3级·硬编码绝对路径", _PATH_LEVEL_3),
    ]
    for label, path in candidates:
        resolved = path.resolve()
        if resolved.is_dir():
            mp3_files = list(resolved.glob("*.mp3"))
            if mp3_files:
                logger.info("音频目录 [%s]: %s (%d MP3)", label, resolved, len(mp3_files))
                return resolved
            else:
                logger.warning("音频目录 [%s] 存在但无 MP3: %s", label, resolved)
        else:
            logger.debug("音频目录 [%s] 不存在: %s", label, resolved)

    logger.error("所有 3 级路径均无效，使用第 1 级兜底: %s", _PATH_LEVEL_1.resolve())
    return _PATH_LEVEL_1.resolve()


# ═════════════════════════════════════════════════════════════════════
#  AudioPlayer
# ═════════════════════════════════════════════════════════════════════


class AudioPlayer:
    """
    封装单词 MP3 发音的播放器。

    音频后端 (按优先级):
      1. winsound (Windows MCI) — 零依赖，内置于 Python，Windows 原生
      2. pygame.mixer          — 当用户额外安装 pygame 时可用
      3. playsound             — 当用户额外安装 playsound 时可用

    Windows MCI 特性:
      - 通过 ctypes 直接调用 winmm.dll，是 Windows 多媒体底层 API
      - 支持 MP3/WAV/WMA 等常见格式
      - 异步非阻塞播放 (SND_ASYNC 语义)
      - 无需任何第三方 Python 包
    """

    def __init__(
        self,
        audio_dir: str | Path | None = None,
        force_backend: str | None = None,
    ) -> None:
        if audio_dir is not None:
            self.audio_dir = Path(audio_dir).resolve()
            logger.info("音频目录 (用户指定): %s", self.audio_dir)
        else:
            self.audio_dir = _resolve_audio_dir()

        self._force_backend: str | None = force_backend
        self._backend: str | None = None
        self._init_backend()

    # ═════════════════════════════════════════════════════════════════
    #  后端初始化
    # ═════════════════════════════════════════════════════════════════

    def _init_backend(self) -> None:
        """按优先级初始化音频后端。"""
        if self._force_backend == "playsound":
            print("[audio] 🔧 force_backend=playsound，尝试强制 playsound", file=sys.stderr)
            if self._init_playsound():
                return
            print("[audio] ❌ playsound 不可用，回退自动探测", file=sys.stderr)

        # 策略 1: Windows MCI (winmm.dll) — 零依赖，最可靠
        if self._init_winsound():
            return

        # 策略 2: pygame (如已安装)
        if self._init_pygame():
            return

        # 策略 3: playsound (如已安装)
        if self._init_playsound():
            return

        msg = "⚠ 所有音频后端均不可用！发音功能将无法工作"
        logger.warning(msg)
        print(f"[audio] {msg}", file=sys.stderr)

    def _init_winsound(self) -> bool:
        """
        初始化 Windows MCI 后端。

        Windows MCI 是操作系统内置组件，通过 winmm.dll 提供。
        不需要任何外部 Python 包。

        检测方式: 尝试调用 winmm.dll 的 mciSendStringW，只要能加载
        DLL 就算成功（实际播放时才会真正打开设备）。
        """
        try:
            # 检查 winmm.dll 是否能正常加载 — 这步如果失败说明系统有问题
            buf = ctypes.create_unicode_buffer(256)
            err_code = _mciSendString("sysinfo all quantity", buf, 256, None)
            # err_code 可能非零，但只要 DLL 调用没抛异常就算成功
            self._backend = "winsound"
            logger.info("✓ 音频后端: Windows MCI (winmm.dll) — 零依赖原生播放")
            print("[audio] ✓ 音频后端: Windows MCI (winmm.dll)", file=sys.stderr)
            return True
        except Exception as e:
            logger.warning("Windows MCI 不可用: %s", e)
            return False

    def _init_pygame(self) -> bool:
        """尝试初始化 pygame.mixer (如已安装)。"""
        try:
            import pygame  # noqa: F401
        except ImportError:
            return False
        try:
            import pygame  # noqa: F811

            # 多重 init 回退策略
            strategies = [
                (44100, -16, 2, 4096, "44100Hz/16bit"),
                (22050, -16, 2, 1024, "22050Hz/16bit"),
            ]
            for freq, size, chan, buf, label in strategies:
                try:
                    if pygame.mixer.get_init():
                        pygame.mixer.quit()
                    pygame.mixer.pre_init(freq, size, chan, buf)
                    pygame.mixer.init()
                    pygame.mixer.music.set_volume(0.8)
                    self._backend = "pygame"
                    logger.info("✓ 音频后端: pygame.mixer (%s)", label)
                    return True
                except Exception:
                    continue

            # 最后尝试默认参数
            if pygame.mixer.get_init():
                pygame.mixer.quit()
            pygame.mixer.init()
            pygame.mixer.music.set_volume(0.8)
            self._backend = "pygame"
            logger.info("✓ 音频后端: pygame.mixer (默认参数)")
            return True
        except Exception:
            return False

    def _init_playsound(self) -> bool:
        """尝试初始化 playsound (如已安装)。"""
        try:
            import playsound  # noqa: F401
            self._backend = "playsound"
            logger.info("✓ 音频后端: playsound")
            return True
        except ImportError:
            return False

    # ═════════════════════════════════════════════════════════════════
    #  播放
    # ═════════════════════════════════════════════════════════════════

    def play(self, word_id: int) -> bool:
        """
        播放指定单词的 MP3 音频。

        参数:
            word_id: 单词 ID

        返回:
            是否成功启动播放。
        """
        mp3_path = (self.audio_dir / f"{word_id}.mp3").resolve()

        if not mp3_path.exists():
            logger.error("❌ 音频文件不存在: %s", mp3_path)
            print(f"[audio] ❌ 文件不存在: {mp3_path}", file=sys.stderr)
            return False

        file_size = mp3_path.stat().st_size
        logger.debug("准备播放: %s (%d bytes)", mp3_path.name, file_size)

        if self._backend == "winsound":
            return self._play_winsound(mp3_path)
        elif self._backend == "pygame":
            return self._play_pygame(mp3_path)
        elif self._backend == "playsound":
            return self._play_playsound(mp3_path)

        logger.error("无可用音频后端！")
        print("[audio] ❌ 无可用音频后端！", file=sys.stderr)
        return False

    # ── Windows MCI 播放 ────────────────────────────────────────────

    def _play_winsound(self, mp3_path: Path) -> bool:
        """
        使用 Windows MCI 异步播放 MP3。

        命令序列:
          1. close word_audio    — 关闭之前的设备
          2. open "path" type mpegvideo alias word_audio  — 打开 MP3
          3. play word_audio from 0  — 从头播放

        返回:
            是否成功发送播放命令。
        """
        path_str = str(mp3_path.resolve())

        # 关闭之前的播放
        _mci_command(f"close {MCI_ALIAS}")

        # 打开 MP3 文件
        # type mpegvideo — 让 MCI 自动识别 MP3 格式
        ok, err = _mci_command(
            f'open "{path_str}" type mpegvideo alias {MCI_ALIAS}'
        )
        if not ok:
            # 某些系统可能需要不同的 type，尝试不带 type
            ok, err = _mci_command(
                f'open "{path_str}" alias {MCI_ALIAS}'
            )
        if not ok:
            logger.error("MCI open 失败: %s\n  文件: %s", err, path_str)
            print(f"[audio] ❌ MCI 无法打开文件: {err}", file=sys.stderr)
            return False

        # 从头播放 (异步)
        ok, err = _mci_command(f"play {MCI_ALIAS} from 0")
        if not ok:
            logger.error("MCI play 失败: %s", err)
            print(f"[audio] ❌ MCI play 失败: {err}", file=sys.stderr)
            return False

        logger.debug("MCI 播放成功 (异步): %s", mp3_path.name)
        return True

    # ── Pygame 播放 (用 Sound 路径) ─────────────────────────────────

    def _play_pygame(self, mp3_path: Path) -> bool:
        try:
            import pygame  # noqa: F811

            # 释放之前的资源
            pygame.mixer.music.stop()
            try:
                pygame.mixer.music.unload()
            except AttributeError:
                pass
            pygame.mixer.stop()
            time.sleep(0.01)

            # 优先 Sound (短音频更可靠)
            try:
                sound = pygame.mixer.Sound(str(mp3_path))
                channel = sound.play()
                if channel is not None:
                    return True
            except Exception:
                pass

            # 回退 Music
            pygame.mixer.music.load(str(mp3_path))
            pygame.mixer.music.play()
            time.sleep(0.05)
            if pygame.mixer.music.get_busy():
                return True

            # 重试一次
            pygame.mixer.music.stop()
            time.sleep(0.02)
            pygame.mixer.music.load(str(mp3_path))
            pygame.mixer.music.play()
            time.sleep(0.05)
            return pygame.mixer.music.get_busy()

        except Exception:
            logger.error("pygame 播放异常:\n%s", traceback.format_exc())
            return False

    # ── Playsound 播放 ──────────────────────────────────────────────

    def _play_playsound(self, mp3_path: Path) -> bool:
        try:
            import playsound  # noqa: F811

            t = threading.Thread(
                target=playsound.playsound,
                args=(str(mp3_path),),
                daemon=True,
            )
            t.start()
            return True
        except Exception:
            logger.error("playsound 播放失败:\n%s", traceback.format_exc())
            return False

    # ── 控制 ──────────────────────────────────────────────────────────

    def stop(self) -> None:
        """停止当前播放 (所有后端)。"""
        # MCI 停止
        _mci_command(f"close {MCI_ALIAS}")

        # Pygame 停止
        try:
            import pygame  # noqa: F811
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
                try:
                    pygame.mixer.music.unload()
                except AttributeError:
                    pass
                pygame.mixer.stop()
        except Exception:
            pass

    # ═════════════════════════════════════════════════════════════════
    #  诊断接口
    # ═════════════════════════════════════════════════════════════════

    @staticmethod
    def diagnose(audio_dir: str | Path | None = None) -> None:
        """
        独立音频诊断工具。

        用法:
            python -c "from word_trainer.audio import AudioPlayer; AudioPlayer.diagnose()"
        """
        out = sys.stderr

        print("=" * 55, file=out)
        print("   🎧 口袋单词机 — 音频系统诊断", file=out)
        print("=" * 55, file=out)

        # 1. 路径检测
        print(file=out)
        print("📁 [1/5] 音频目录检测", file=out)
        resolved = _resolve_audio_dir()
        print(f"      最终路径: {resolved}", file=out)
        if resolved.is_dir():
            mp3s = list(resolved.glob("*.mp3"))
            print(f"      MP3 文件: {len(mp3s)} 个", file=out)
            if mp3s:
                sizes = [f.stat().st_size for f in mp3s[:5]]
                print(f"      前 5 个大小: {sizes} bytes", file=out)
        else:
            print("      ❌ 目录不存在！", file=out)

        # 2. 运行环境
        print(file=out)
        print("🐍 [2/5] 运行环境", file=out)
        print(f"      Python: {sys.version}", file=out)
        print(f"      Platform: {sys.platform}", file=out)
        print(f"      CWD: {Path.cwd()}", file=out)

        # 3. Windows MCI 检测
        print(file=out)
        print("🔊 [3/5] Windows MCI (winmm.dll) 检测", file=out)
        try:
            buf = ctypes.create_unicode_buffer(256)
            _mciSendString("sysinfo all quantity", buf, 256, None)
            print("      ✅ winmm.dll 加载成功，MCI 可用", file=out)
        except Exception as e:
            print(f"      ❌ winmm.dll 调用异常: {e}", file=out)

        # 4. Mixer 初始化测试
        print(file=out)
        print("🔌 [4/5] AudioPlayer 初始化测试", file=out)
        player = AudioPlayer(audio_dir=audio_dir or resolved)
        print(f"      后端: {player._backend}", file=out)

        # 5. 实际播放测试
        print(file=out)
        print("🎵 [5/5] 实际播放测试", file=out)
        if mp3s := list(resolved.glob("*.mp3")):
            test_file = mp3s[0]
            word_id = int(test_file.stem)
            print(f"      测试文件: {test_file.name} ({test_file.stat().st_size} bytes)",
                  file=out)
            print(f"      正在播放... (请听耳机/喇叭)", file=out)
            result = player.play(word_id)
            print(f"      播放返回: {result}", file=out)
            if result:
                time.sleep(1)
                print("      (播放启动成功，请确认是否听到声音)", file=out)
        else:
            print("      ❌ 无 MP3 文件可测试", file=out)

        print(file=out)
        print("=" * 55, file=out)
        print("   诊断完成。", file=out)
        print("=" * 55, file=out)
