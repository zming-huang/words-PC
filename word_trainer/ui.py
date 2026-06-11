"""
ui.py — Tkinter 图形界面 (重构版：25 词分组 + 错词重背)
========================================================
480x480 仿真口袋单词机界面。

核心变更:
  1. 25 词分组关卡机制 (GROUP_SIZE=25)
  2. 内存缓冲:  SRS 更新先存内存，组通关后才批量落盘
  3. 小组结算界面:  通关统计 / 重背重试
  4. 修复音频播放死锁问题 (audio.py 配合)
"""

import tkinter as tk
from tkinter import ttk
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .database import Database
    from .audio import AudioPlayer

from .srs import get_next_review

logger = logging.getLogger("word_trainer.ui")

# ── 常量 ─────────────────────────────────────────────────────────────
GROUP_SIZE = 25          # 每组单词数
PASS_THRESHOLD = 7       # 允许的最大错词数
MAX_BOX = 5              # SRS 最高盒子编号

# ── 模式 ─────────────────────────────────────────────────────────────
MODE_REVIEW = "review"
MODE_SETTLEMENT = "settlement"
MODE_COMPLETE = "complete"

# ── 配色 ─────────────────────────────────────────────────────────────
COLOR_BG = "#0f0f23"
COLOR_FG = "#ffffff"
COLOR_PHONETIC = "#6b7b8d"
COLOR_TRANSLATION = "#ffd700"
COLOR_PROGRESS_TEXT = "#8899aa"
COLOR_BTN_BG = "#1e1e3a"
COLOR_BTN_KNOWN = "#00bcd4"
COLOR_BTN_UNKNOWN = "#ff5252"
COLOR_BTN_TEXT = "#ffffff"
COLOR_BAR_TROUGH = "#1a1a35"
COLOR_BAR_ACCENT = "#00d2ff"
COLOR_SETTLEMENT_PASS = "#00e676"
COLOR_SETTLEMENT_FAIL = "#ff5252"


class WordTrainerUI:
    """
    口袋单词机主界面类 (重构版)。

    新增功能:
      1. 25 词分组关卡 — 单词划分为 25 个一组
      2. 错词重背 — 错词 > 7 则整组重来
      3. 内存缓冲 — 通关后才批量写入数据库
      4. 小组结算界面 — 通关 / 重背可视化
    """

    FADE_STEPS = 12
    FADE_MS = 25

    def __init__(self, database: "Database", audio_player: "AudioPlayer") -> None:
        self.db = database
        self.audio = audio_player

        # ── 全量队列 (只读，永不修改) ──
        self.full_queue: list[dict] = []

        # ── 当前组状态 ──
        self.group: list[dict] = []      # 当前组的单词副本 (可修改)
        self.group_start: int = 0        # 在 full_queue 中的起始索引
        self.group_pos: int = 0          # 组内位置 (0 ~ len(group)-1)
        self.wrong_in_group: int = 0     # 本组不认识计数
        self._group_num: int = 0         # 第几组 (1-based, 用于显示)
        self._total_groups: int = 0

        # ── 不认识词续背机制 ──
        # 通关后，本组「不认识」的词存入此缓存，
        # 下一组加载时优先插入到组首，实现立即重背
        self._carryover_words: list[dict] = []

        # ── 视图状态 ──
        self.mode: str = MODE_REVIEW
        self.showing_translation: bool = False
        self._pending_known_reset: bool = False
        self._fade_after_id: str | None = None
        self._settlement_passed: bool = False

        # ── 加载数据库 ──
        self._load_queue()

        # ── 创建窗口 ──
        self.root = tk.Tk()
        self.root.title("口袋单词机 v2.0 · 25 词分组")
        self.root.geometry("480x480")
        self.root.resizable(False, False)
        self.root.configure(bg=COLOR_BG)

        self._build_ui()
        self._bind_keys()

        # ── 初始显示 ──
        if self.mode == MODE_COMPLETE:
            self._show_complete()
        elif self.group:
            self.root.after(50, self._display_current_word)

    # ═══════════════════════════════════════════════════════════════════
    #  队列 / 组管理
    # ═══════════════════════════════════════════════════════════════════

    def _load_queue(self) -> None:
        """从数据库加载复习队列，并加载第一组。"""
        self.full_queue = self.db.get_review_queue()
        self._total_groups = max(
            1,
            (len(self.full_queue) + GROUP_SIZE - 1) // GROUP_SIZE,
        )
        logger.info(
            "复习队列: %d 个单词, 共 %d 组",
            len(self.full_queue), self._total_groups,
        )
        self._load_next_group()

    def _load_next_group(self) -> None:
        """
        加载下一组:
          - 将上一组「不认识」的词 (carryover) 插入组首，优先重背
          - 再从 full_queue 加载新词填满 GROUP_SIZE
          - 更新 group_start 指针 (仅新词计数)
        """
        # 当前 carryover 已占用的槽位数
        carryover_count = len(self._carryover_words)
        slot_count = GROUP_SIZE - carryover_count  # 还能加多少新词

        # 判断是否已无更多内容
        queue_exhausted = self.group_start >= len(self.full_queue)
        if queue_exhausted and not self._carryover_words:
            self.mode = MODE_COMPLETE
            return

        # 从 full_queue 加载新词
        new_words: list[dict] = []
        if slot_count > 0 and not queue_exhausted:
            end = min(self.group_start + slot_count, len(self.full_queue))
            new_words = [dict(w) for w in self.full_queue[self.group_start:end]]

        if not self._carryover_words and not new_words:
            self.mode = MODE_COMPLETE
            return

        # 合并: carryover(重背) + new_words(新词)
        self.group = self._carryover_words + new_words
        self._carryover_words = []           # 清空缓存
        self.group_start += len(new_words)   # 仅新词推进指针
        self.group_pos = 0
        self.wrong_in_group = 0
        self._group_num += 1
        self.mode = MODE_REVIEW

        # 日志
        if carryover_count > 0:
            logger.info(
                "加载第 %d/%d 组: %d 个不认识(续背) + %d 个新词 = %d 词",
                self._group_num, self._total_groups,
                carryover_count, len(new_words), len(self.group),
            )
        else:
            logger.info(
                "加载第 %d/%d 组 [%d..%d] 共 %d 词",
                self._group_num, self._total_groups,
                self.group_start - len(new_words) + 1,
                self.group_start,
                len(self.group),
            )

    # ═══════════════════════════════════════════════════════════════════
    #  UI 构建
    # ═══════════════════════════════════════════════════════════════════

    def _build_ui(self) -> None:
        """构建 480x480 完整布局。"""
        # ====== 顶部: 进度条 (始终可见) ======
        self.top_frame = tk.Frame(self.root, bg=COLOR_BG, height=60)
        self.top_frame.pack(fill=tk.X, padx=20, pady=(15, 0))
        self.top_frame.pack_propagate(False)

        self.progress_label = tk.Label(
            self.top_frame, text="",
            bg=COLOR_BG, fg=COLOR_PROGRESS_TEXT,
            font=("Helvetica", 10), anchor=tk.W,
        )
        self.progress_label.pack(fill=tk.X)

        style = ttk.Style()
        style.theme_use("default")
        style.configure(
            "Review.Horizontal.TProgressbar",
            background=COLOR_BAR_ACCENT,
            troughcolor=COLOR_BAR_TROUGH,
            thickness=6, borderwidth=0,
        )
        self.progress_bar = ttk.Progressbar(
            self.top_frame, style="Review.Horizontal.TProgressbar",
            length=440, mode="determinate",
        )
        self.progress_bar.pack(fill=tk.X, pady=(6, 0))

        # ====== 内容容器 (切换 review / settlement) ======
        self.content_frame = tk.Frame(self.root, bg=COLOR_BG)
        self.content_frame.pack(expand=True, fill=tk.BOTH)

        # ── 复习界面 ──
        self._build_review_ui()

        # ── 结算界面 ──
        self._build_settlement_ui()

        # 初始显示复习界面
        self.review_frame.pack(expand=True, fill=tk.BOTH)

    def _build_review_ui(self) -> None:
        """构建复习模式的子界面。"""
        self.review_frame = tk.Frame(self.content_frame, bg=COLOR_BG)

        # 中央: 单词 + 音标
        self.center_frame = tk.Frame(self.review_frame, bg=COLOR_BG)
        self.center_frame.pack(expand=True, fill=tk.BOTH, padx=25)

        self.word_label = tk.Label(
            self.center_frame, text="",
            bg=COLOR_BG, fg=COLOR_FG,
            font=("Helvetica", 34, "bold"),
            anchor=tk.CENTER, justify=tk.CENTER,
        )
        self.word_label.pack(expand=True, pady=(60, 5))

        self.phonetic_label = tk.Label(
            self.center_frame, text="",
            bg=COLOR_BG, fg=COLOR_PHONETIC,
            font=("Helvetica", 14),
            anchor=tk.CENTER,
        )
        self.phonetic_label.pack(pady=(0, 15))

        # 释义区域 (默认隐藏，点「不认识」后展开)
        self.trans_frame = tk.Frame(self.review_frame, bg=COLOR_BG, height=60)
        self.trans_frame.pack(fill=tk.X, padx=20, pady=(0, 5))
        self.trans_frame.pack_propagate(False)

        self.trans_label = tk.Label(
            self.trans_frame, text="",
            bg=COLOR_BG, fg=COLOR_TRANSLATION,
            font=("Helvetica", 13),
            wraplength=440, justify=tk.CENTER, anchor=tk.CENTER,
        )
        self.trans_label.pack(expand=True, fill=tk.BOTH)

        # 底部按钮
        self.bottom_frame = tk.Frame(self.review_frame, bg=COLOR_BG, height=80)
        self.bottom_frame.pack(fill=tk.X, padx=12, pady=(0, 16))
        self.bottom_frame.pack_propagate(False)

        btn_font = ("Helvetica", 11, "bold")
        btn_relief = tk.FLAT
        btn_cursor = "hand2"

        self.btn_unknown = tk.Button(
            self.bottom_frame,
            text="← 不认识", font=btn_font,
            bg=COLOR_BTN_UNKNOWN, fg=COLOR_BTN_TEXT,
            activebackground="#ff7070",
            relief=btn_relief, padx=10, pady=8,
            cursor=btn_cursor, command=self._on_unknown,
        )
        self.btn_unknown.pack(side=tk.LEFT, padx=4)

        self.btn_pronounce = tk.Button(
            self.bottom_frame,
            text="🔊 发音 [Space]", font=btn_font,
            bg=COLOR_BTN_BG, fg=COLOR_BTN_TEXT,
            activebackground="#2d2d55",
            relief=btn_relief, padx=10, pady=8,
            cursor=btn_cursor, command=self._on_pronounce,
        )
        self.btn_pronounce.pack(side=tk.LEFT, padx=4, expand=True)

        self.btn_known = tk.Button(
            self.bottom_frame,
            text="认识 →", font=btn_font,
            bg=COLOR_BTN_KNOWN, fg=COLOR_BTN_TEXT,
            activebackground="#26e8ff",
            relief=btn_relief, padx=10, pady=8,
            cursor=btn_cursor, command=self._on_known,
        )
        self.btn_known.pack(side=tk.RIGHT, padx=4)

    def _build_settlement_ui(self) -> None:
        """构建小组结算界面。"""
        self.settlement_frame = tk.Frame(self.content_frame, bg=COLOR_BG)

        # 上方留白，让标题在视觉中间
        self.settlement_frame_top = tk.Frame(
            self.settlement_frame, bg=COLOR_BG, height=100,
        )
        self.settlement_frame_top.pack(fill=tk.X)
        self.settlement_frame_top.pack_propagate(False)

        self.settlement_title = tk.Label(
            self.settlement_frame, text="",
            bg=COLOR_BG, fg=COLOR_FG,
            font=("Helvetica", 28, "bold"),
        )
        self.settlement_title.pack(pady=(0, 15))

        self.settlement_info = tk.Label(
            self.settlement_frame, text="",
            bg=COLOR_BG, fg=COLOR_PROGRESS_TEXT,
            font=("Helvetica", 13),
            justify=tk.CENTER,
        )
        self.settlement_info.pack(pady=(0, 40))

        self.settlement_btn = tk.Button(
            self.settlement_frame, text="",
            font=("Helvetica", 13, "bold"),
            relief=tk.FLAT, padx=28, pady=12,
            cursor="hand2",
            command=self._on_settlement_click,
        )
        self.settlement_btn.pack()

        # 底部留白
        self.settlement_frame_bottom = tk.Frame(
            self.settlement_frame, bg=COLOR_BG, height=80,
        )
        self.settlement_frame_bottom.pack(fill=tk.X)
        self.settlement_frame_bottom.pack_propagate(False)

    # ═══════════════════════════════════════════════════════════════════
    #  键盘绑定
    # ═══════════════════════════════════════════════════════════════════

    def _bind_keys(self) -> None:
        """绑定键盘快捷键。
        复习模式:  ← 不认识  → 认识  Space 发音
        结算模式:  Enter 触发结算按钮
        """
        self.root.bind("<Right>", lambda e: self._on_known())
        self.root.bind("<Left>", lambda e: self._on_unknown())
        self.root.bind("<space>", lambda e: self._on_pronounce())
        self.root.bind("<Key-space>", lambda e: self._on_pronounce())
        self.root.bind("<Return>", lambda e: self._on_settlement_click())
        self.root.bind("<KP_Enter>", lambda e: self._on_settlement_click())

    # ═══════════════════════════════════════════════════════════════════
    #  单词展示
    # ═══════════════════════════════════════════════════════════════════

    def _display_current_word(self) -> None:
        """显示 group[group_pos] 位置的单词 (含淡入动画)。"""
        # 取消之前的淡入
        if self._fade_after_id:
            self.root.after_cancel(self._fade_after_id)
            self._fade_after_id = None

        if not self.group or self.group_pos >= len(self.group):
            return

        w = self.group[self.group_pos]

        self.word_label.config(text=w["word"])
        phonetic = (w.get("phonetic") or "").strip()
        self.phonetic_label.config(text=phonetic)

        # 重置释义状态
        self.showing_translation = False
        self._pending_known_reset = False
        self.trans_label.config(text="")
        self.btn_unknown.config(
            text="← 不认识",
            bg=COLOR_BTN_UNKNOWN,
            activebackground="#ff7070",
        )

        self._update_progress()
        self._fade_in()

        # 自动播放音频 — 单词出现时立即发音 (异步，不阻塞 UI)
        self.audio.play(w["id"])

    def _update_progress(self) -> None:
        """更新进度条和组信息。"""
        group_total = len(self.group)
        group_done = self.group_pos

        overall_done = self.group_start + self.group_pos
        overall_total = len(self.full_queue)

        self.progress_label.config(
            text=(
                f"第 {self._group_num}/{self._total_groups} 组"
                f"  ·  本组 {group_done}/{group_total}"
                f"  ·  错词 {self.wrong_in_group}"
                f"  |  进度 {overall_done}/{overall_total}"
            )
        )
        self.progress_bar["maximum"] = max(overall_total, 1)
        self.progress_bar["value"] = overall_done

    # ── 淡入 ──────────────────────────────────────────────────────────

    def _fade_in(self) -> None:
        """逐帧渐入：文字从背景色渐变为白色 (12 帧, ~300ms)。"""
        self._fade_step = 0

        def _step() -> None:
            self._fade_step += 1
            if self._fade_step > self.FADE_STEPS:
                self.word_label.config(fg=COLOR_FG)
                self._fade_after_id = None
                return
            # 线性插值 #0F0F23 -> #FFFFFF
            r1, g1, b1 = 0x0F, 0x0F, 0x23
            r2, g2, b2 = 0xFF, 0xFF, 0xFF
            t = self._fade_step / self.FADE_STEPS
            r = int(r1 + (r2 - r1) * t)
            g = int(g1 + (g2 - g1) * t)
            b = int(b1 + (b2 - b1) * t)
            self.word_label.config(fg=f"#{r:02x}{g:02x}{b:02x}")
            self._fade_after_id = self.root.after(self.FADE_MS, _step)

        _step()

    # ═══════════════════════════════════════════════════════════════════
    #  事件处理 — 复习模式
    # ═══════════════════════════════════════════════════════════════════

    def _on_known(self) -> None:
        """
        【认识】(内存缓冲版):
          1. 播放当前单词音频
          2. box_id + 1 (clamp=5)，更新到内存 (不落盘)
          3. 如果已是组内最后一词 → 结算；否则 → 下一词 (淡入)
        """
        if self.mode != MODE_REVIEW or not self._can_advance():
            return

        w = self.group[self.group_pos]

        # 内存缓冲 SRS 变更
        new_box = min(w["box_id"] + 1, MAX_BOX)
        w["box_id"] = new_box
        w["next_review"] = get_next_review(new_box)

        # 播放音频
        self.audio.play(w["id"])

        logger.debug(
            "认识 [%d/%d] %s  box=%d",
            self.group_pos + 1, len(self.group),
            w["word"], new_box,
        )

        self._advance()

    def _on_unknown(self) -> None:
        """
        【不认识】(两阶段 + 内存缓冲):

        阶段 1 — 点击「不认识」:
          - 展示中文释义
          - box_id=0，存入内存 (不落盘)
          - wrong_in_group += 1
          - 按钮变为「查看下一个 ←」

        阶段 2 — 点击「查看下一个」:
          - 直接前进 (SRS 已在阶段 1 记录)
          - 如为组内最后词 → 结算
        """
        if self.mode != MODE_REVIEW or not self._can_advance():
            return

        w = self.group[self.group_pos]

        # 阶段 2: 已展示释义 → 前进
        if self._pending_known_reset:
            self._advance()
            return

        # 阶段 1: 展示释义 + 缓冲重置
        self.showing_translation = True
        self._pending_known_reset = True
        self.trans_label.config(text=w["trans"])
        self.btn_unknown.config(text="查看下一个 ←")

        # 内存缓冲: box_id = 0
        w["box_id"] = 0
        w["next_review"] = get_next_review(0)
        self.wrong_in_group += 1

        logger.debug(
            "不认识 [%d/%d] %s  wrong=%d",
            self.group_pos + 1, len(self.group),
            w["word"], self.wrong_in_group,
        )

    def _on_pronounce(self) -> None:
        """重复播放当前单词的音频。"""
        if self.mode != MODE_REVIEW:
            return
        if not self.group or self.group_pos >= len(self.group):
            return
        self.audio.play(self.group[self.group_pos]["id"])

    # ── 辅助 ──────────────────────────────────────────────────────────

    def _can_advance(self) -> bool:
        return bool(self.group and self.group_pos < len(self.group))

    def _advance(self) -> None:
        """前进到组内下一个单词；如已是最后词则结算。"""
        self.group_pos += 1
        if self.group_pos >= len(self.group):
            self._show_settlement()
        else:
            self._display_current_word()

    # ═══════════════════════════════════════════════════════════════════
    #  小组结算
    # ═══════════════════════════════════════════════════════════════════

    def _show_settlement(self) -> None:
        """切换至小组结算界面。"""
        self.mode = MODE_SETTLEMENT

        # 切换帧
        self.review_frame.pack_forget()
        self.settlement_frame.pack(expand=True, fill=tk.BOTH)

        passed = self.wrong_in_group <= PASS_THRESHOLD
        self._settlement_passed = passed

        if passed:
            # ✅ 通关: 批量落盘
            self._batch_write_group()
            self.settlement_title.config(
                text="🎉 恭喜通关！",
                fg=COLOR_SETTLEMENT_PASS,
            )
            self.settlement_info.config(
                text=(
                    f"组 {self._group_num}/{self._total_groups}  ·  {len(self.group)} 词"
                    f"  ·  错词 {self.wrong_in_group}"
                    f"{'  (全部正确!)' if self.wrong_in_group == 0 else ''}\n"
                    f"错词率 {self.wrong_in_group}/{PASS_THRESHOLD}，"
                    f"已全部记入复习计划"
                ),
            )
            self.settlement_btn.config(
                text="进入下一组 →",
                bg=COLOR_SETTLEMENT_PASS,
                fg="#000000",
                activebackground="#69f0ae",
            )
        else:
            # ❌ 未通关: 丢弃内存数据
            self.settlement_title.config(
                text="🔄 本组错词较多",
                fg=COLOR_SETTLEMENT_FAIL,
            )
            self.settlement_info.config(
                text=(
                    f"不认识 {self.wrong_in_group} 个 "
                    f"(超过上限 {PASS_THRESHOLD} 个)\n"
                    f"请重新复习本组，确保错词率达标！"
                ),
            )
            self.settlement_btn.config(
                text="重新复习本组",
                bg=COLOR_SETTLEMENT_FAIL,
                fg=COLOR_BTN_TEXT,
                activebackground="#ff7070",
            )

        logger.info(
            "组 %d 结算: wrong=%d/%d  %s",
            self._group_num,
            self.wrong_in_group, PASS_THRESHOLD,
            "✅ 通关" if passed else "🔄 重背",
        )

    def _on_settlement_click(self) -> None:
        """结算按钮的统一回调。"""
        if self.mode != MODE_SETTLEMENT:
            return

        # 恢复复习界面
        self.settlement_frame.pack_forget()
        self.review_frame.pack(expand=True, fill=tk.BOTH)

        if self._settlement_passed:
            # 通关 → 加载下一组 (group_start 由 _load_next_group 内部更新)
            self._load_next_group()
            if self.mode == MODE_REVIEW:
                self._display_current_word()
        else:
            # 重背 → 重置本组
            self._reset_group()

    def _reset_group(self) -> None:
        """
        重置当前组: 从 full_queue 重新加载原始数据 (丢弃内存中的修改).
        同时清空 carryover 缓存，避免上一组的不认识词被无限循环续背。
        _group_num 不变 (仍为同一组).
        """
        self._carryover_words = []
        end = min(self.group_start + GROUP_SIZE, len(self.full_queue))
        self.group = [dict(w) for w in self.full_queue[self.group_start:end]]
        self.group_pos = 0
        self.wrong_in_group = 0
        self.mode = MODE_REVIEW
        self._display_current_word()
        logger.info("重置第 %d 组，重新开始背诵", self._group_num)

    def _batch_write_group(self) -> None:
        """
        将当前组的 SRS 变更批量写入数据库 (原子事务)，
        并标记通关状态:
          - ✅「认识」的词 → group_completed=1 (下次跳过)
          - 🔄「不认识」的词 → 存入 carryover 缓存，下一组优先重背
        """
        updates = [
            (w["box_id"], w["next_review"], w["id"])
            for w in self.group
        ]
        try:
            self.db.batch_update_words(updates)

            # 区分认识 / 不认识
            known_words = [w for w in self.group if w["box_id"] > 0]
            unknown_words = [w for w in self.group if w["box_id"] == 0]

            # 认识词 → 通关标记
            known_ids = [w["id"] for w in known_words]
            if known_ids:
                self.db.batch_complete_group(known_ids)

            # 不认识词 → 存入 carryover，下一组优先重背
            # 深拷贝，避免后续修改影响缓存
            self._carryover_words = [dict(w) for w in unknown_words]

            logger.info(
                "批量落盘: 第 %d 组 | %d 认识(通关) + %d 不认识(续背)",
                self._group_num,
                len(known_words),
                len(unknown_words),
            )
        except Exception as e:
            logger.error("批量落盘失败: %s", e)
            self._carryover_words = []  # 失败时清空，避免状态不一致

    # ═══════════════════════════════════════════════════════════════════
    #  全部完成
    # ═══════════════════════════════════════════════════════════════════

    def _show_complete(self) -> None:
        """所有组已完成或队列为空。"""
        self.mode = MODE_COMPLETE
        self.word_label.config(text="🎉 今日复习全部完成！", fg=COLOR_FG)
        self.phonetic_label.config(
            text="太棒了，明天再来吧！", fg=COLOR_PHONETIC,
        )
        self.trans_label.config(text="")
        self.progress_label.config(text="✅ 全部组通关！复习完成！")
        self.progress_bar["value"] = self.progress_bar["maximum"]
        self.btn_known.config(state=tk.DISABLED)
        self.btn_unknown.config(state=tk.DISABLED)
        self.btn_pronounce.config(state=tk.DISABLED)

        # 如果在结算模式，切回 review 以显示完成信息
        if hasattr(self, "settlement_frame"):
            self.settlement_frame.pack_forget()
            self.review_frame.pack(expand=True, fill=tk.BOTH)

    # ═══════════════════════════════════════════════════════════════════
    #  启动
    # ═══════════════════════════════════════════════════════════════════

    def run(self) -> None:
        logger.info("口袋单词机 v2.0 启动 (480x480, %d 词分组)", GROUP_SIZE)
        self.root.mainloop()
