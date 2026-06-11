"""
srs.py — 艾宾浩斯 SRS 核心算法
=============================
简易间隔规则 (Spaced Repetition Simplified):
    box 0: 立即 (0 秒)
    box 1: 5 分钟后
    box 2: 30 分钟后
    box 3: 12 小时后
    box 4: 1 天后
    box 5: 7 天后
"""

import time

# 间隔定义 (单位: 秒)
SRS_INTERVALS: list[int] = [
    0,              # box 0:  立即
    5 * 60,         # box 1:  5 分钟
    30 * 60,        # box 2:  30 分钟
    12 * 3600,      # box 3:  12 小时
    24 * 3600,      # box 4:  1 天
    7 * 86400,      # box 5:  7 天
]


def get_next_review(box_id: int) -> int:
    """
    根据当前 box_id 计算下一次复习时间戳 (Unix epoch 秒).

    参数:
        box_id: 当前单词的盒子编号 (0 ~ 5).

    返回:
        下一次复习的 Unix 时间戳 (int).
    """
    if box_id < 0:
        box_id = 0
    if box_id >= len(SRS_INTERVALS):
        box_id = len(SRS_INTERVALS) - 1
    interval = SRS_INTERVALS[box_id]
    return int(time.time()) + interval
