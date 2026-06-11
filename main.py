#!/usr/bin/env python3
"""
main.py — 口袋单词机 PC 仿真版 入口
====================================
1:1 仿真 1.54 英寸 480x480 高分屏的背单词设备。

用法:
    python main.py

依赖:
    pip install pygame  (推荐，非阻塞音频播放)
    或 pip install playsound  (备选回退)
"""

import sys
import os
import logging

# ── 日志配置 ──────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("main")

# ── 确保能找到 word_trainer 包 ────────────────────────────────────────
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def check_resources() -> bool:
    """检查必要的资源文件是否存在，启动前快速校验。"""
    db_path = os.path.join(PROJECT_ROOT, "dict.db")
    audio_dir = os.path.join(PROJECT_ROOT, "audio")

    ok = True

    if not os.path.isfile(db_path):
        logger.error("数据库不存在: %s", db_path)
        logger.error("请先运行 python build_dict.py 构建词库")
        ok = False
    else:
        logger.info("✓ 数据库: %s", db_path)

    if not os.path.isdir(audio_dir):
        logger.warning("音频目录不存在: %s", audio_dir)
        logger.warning("发音功能将不可用，可运行 python download_audio.py 下载音频")
    else:
        mp3_count = len([
            f for f in os.listdir(audio_dir)
            if f.endswith(".mp3") and f[:-4].isdigit()
        ])
        logger.info("✓ 音频文件: %d 个 MP3", mp3_count)

    return ok


def main() -> None:
    # 强制 stdout 使用 UTF-8 (Windows 兼容)
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:
        pass

    print("=" * 50)
    print("   口袋单词机 · PC 仿真版  v1.0")
    print("   1:1 模拟 1.54 英寸 480×480 高分屏")
    print("=" * 50)
    print()

    # 检查资源（非致命，缺失音频仍可运行）
    check_resources()

    # 延迟导入，避免首次启动报错
    from word_trainer.database import Database
    from word_trainer.audio import AudioPlayer
    from word_trainer.ui import WordTrainerUI

    # 初始化各个模块
    logger.info("初始化数据库连接...")
    db = Database()

    total = db.get_total_count()
    review = db.get_review_count()
    logger.info("词库: %d 个单词 | 待复习: %d 个", total, review)

    logger.info("初始化音频播放器...")
    audio = AudioPlayer()

    logger.info("启动 UI (480x480)...")
    ui = WordTrainerUI(database=db, audio_player=audio)

    try:
        ui.run()
    except KeyboardInterrupt:
        pass
    finally:
        logger.info("正在关闭数据库连接...")
        db.close()
        logger.info("再见！")


if __name__ == "__main__":
    main()
