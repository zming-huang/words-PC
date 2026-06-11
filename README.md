# 口袋单词机 · 仿真版

## Pocket Word Trainer · PC Simulator

## ポケット単語マシン · PCシミュレーター

> **1:1 仿真 1.54 英寸 480×480 高分屏 · 基于艾宾浩斯记忆法**  
> **1:1 Simulate 1.54" 480×480 Hi-Res Screen · Based on SRS**  
> **1.54インチ 480×480高精細画面を1:1で再現 · SRS記憶法採用**

---

## 目錄 · Contents · 目次

| 语言 Language 言語 | 章节 Section セクション |
|---|---|
| [中文](#中文) | [English](#english) | [日本語](#日本語) |

---

<div id="中文"></div>

## 🇨🇳 中文

### 项目简介

**口袋单词机**是一台 1:1 数字仿真背单词设备，在 PC 上完美模拟 1.54 英寸 480×480 高分屏的单词记忆卡片机。

内置 **艾宾浩斯间隔重复系统 (SRS)**，将 CET4/CET6 词库按 25 词一组分关卡，配合原声发音和即时反馈，让背单词真正高效。

### 功能特性

- 🎯 **25 词分组关卡** — 每组最多 25 个单词，通关/重背机制
- 🧠 **SRS 算法** — 6 级间隔重复（即时 / 5min / 30min / 12h / 1d / 7d）
- 🔊 **原生 Windows 音频** — 零依赖调用 winmm.dll，无需安装额外包
- 🔄 **错词续背** — 通关后不认识单词立即进入下一组首轮重背
- 📊 **可视化进度** — 组进度 + 全局进度 + 错词计数实时展示
- 🎨 **480×480 暗色 UI** — Tkinter 原生组件，简洁美观
- ⌨️ **全键盘操作** — ← 不认识 / → 认识 / Space 发音 / Enter 结算

### 系统要求

- **Python** ≥ 3.9
- **操作系统** Windows（音频功能依赖 winmm.dll）
- **依赖** `pip install -r requirements.txt`（Pygame 可选）

### 目录结构

```
words-PC/
├── main.py                 # 程序入口
├── build_dict.py           # 词库构建脚本
├── download_audio.py       # 音频下载脚本
├── dict.db                 # SQLite3 词库数据库
├── requirements.txt        # Python 依赖
├── audio/                  # MP3 发音文件 (audio/{id}.mp3)
└── word_trainer/           # 核心模块包
    ├── __init__.py
    ├── database.py         # 数据库操作 (SQLite3)
    ├── audio.py            # 音频播放 (Windows MCI)
    ├── srs.py              # SRS 间隔重复算法
    └── ui.py               # Tkinter 图形界面
```

### 快速开始

```bash
# 1. 下载项目并安装依赖
pip install -r requirements.txt

# 2. 构建词库 (从 KyleBing/english-vocabulary 下载 CET4/CET6)
python build_dict.py

# 3. 下载音频 (从有道词典 API 批量下载 MP3 发音)
python download_audio.py

# 4. 启动背单词
python main.py
```

### 操作说明

| 操作 | 键盘 | 说明 |
|---|---|---|
| 认识 | `→` / 点击「认识」 | box_id + 1，播放音频，进入下一词 |
| 不认识 | `←` / 点击「不认识」 | 展开中文释义，box_id = 0 |
| 继续 | `←` / 点击「查看下一个」 | 已看过释义后，进入下一词 |
| 发音 | `Space` / 点击「发音」 | 重播当前单词音频 |
| 结算 | `Enter` | 小组结算界面中，点击/回车进入下一组 |

### 词库制作 (`build_dict.py`)

**数据来源：**
- **主数据源** — [KyleBing/english-vocabulary](https://github.com/KyleBing/english-vocabulary) 开源词库
  - 纯文本格式：`CET4-乱序.txt`、`CET6-乱序.txt`（格式：`word\t词性. 释义`）
  - JSON 格式：`CET4_1~3.json`、`CET6_1~3.json`（含音标）

**工作流程：**
1. 从 GitHub 下载 CET4/CET6 纯文本文件（快速、可靠）
2. 解析 `词\t释义` 格式，写入 SQLite3 数据库 (`dict.db`)
3. 再从 JSON 文件下载音标（含 UK/US 发音标注）
4. 与已有词条匹配，更新 `phonetic` 字段

**数据库表结构 (`words` 表)：**

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | INTEGER PK | 自增主键（对应 `audio/{id}.mp3`） |
| `word` | TEXT UNIQUE | 单词原文 |
| `phonetic` | TEXT | 音标（UK: xxx / US: xxx） |
| `trans` | TEXT | 中文释义 |
| `box_id` | INTEGER | SRS 盒子编号（0~5） |
| `next_review` | INTEGER | Unix 时间戳，下次复习时间 |
| `group_completed` | INTEGER | 组通关标记（0=未通关, 1=已通关） |

**输出：** 约 5000+ CET4/CET6 单词的 `dict.db`。

### 音频采集 (`download_audio.py`)

**数据来源：** 有道词典公开发音 API  
**接口格式：** `http://dict.youdao.com/dictvoice?type={accent}&audio={word}`

**工作流程：**
1. 从 `dict.db` 读取所有单词及对应 `id`
2. 通过有道 API 逐个下载 MP3（多线程，默认 5 个并发）
3. 全局速率限制（默认 0.2s/请求，避免触发限流）
4. 自动跳过已存在且有效（>500 字节）的 MP3
5. 文件保存为 `audio/{id}.mp3`（如 `audio/1024.mp3`）

**命令行参数：**

| 参数 | 说明 | 默认值 |
|---|---|---|
| `--accent 1/2` | 1=英式发音, 2=美式发音 | 2 |
| `--workers N` | 并发下载线程数 | 5 |
| `--delay N` | 请求间全局延迟（秒） | 0.2 |
| `--resume` | 跳过已存在的有效文件 | — |
| `--limit N` | 仅下载前 N 个单词（测试用） | — |

**失败处理：**
- 下载失败自动记录到 `audio/_failed.json`
- 重新运行即可自动跳过已下载的文件

### 核心架构

```
main.py (入口)
  ├── Database (database.py)    — SQLite3 CRUD，SRS 状态管理
  ├── AudioPlayer (audio.py)    — Windows MCI 原生播放
  ├── SRS (srs.py)              — 间隔重复时间计算
  └── WordTrainerUI (ui.py)     — Tkinter 480×480 界面
```

**SRS 间隔规则：**

| box_id | 间隔 |
|---|---|
| 0 | 立即（不认识） |
| 1 | 5 分钟 |
| 2 | 30 分钟 |
| 3 | 12 小时 |
| 4 | 1 天 |
| 5 | 7 天 |

**通关机制：**
- 每组 25 词，错词上限 7 个
- ≤ 7 错 → 通关，认识词标记 `group_completed=1`，错词进入下一组首轮
- > 7 错 → 整组重背，丢弃本轮进度

---

<div id="english"></div>

## 🇬🇧 English

### Overview

**Pocket Word Trainer** is a 1:1 digital simulation of a word memorization device, perfectly replicating a 1.54-inch 480×480 Hi-Res screen on PC.

Built with an **Ebbinghaus Spaced Repetition System (SRS)**, it structures CET4/CET6 vocabulary into 25-word groups with native pronunciation and instant feedback for truly efficient memorization.

### Features

- 🎯 **25-Word Group Levels** — Max 25 words per group with pass/retry mechanics
- 🧠 **SRS Algorithm** — 6-tier spaced repetition (instant / 5min / 30min / 12h / 1d / 7d)
- 🔊 **Native Windows Audio** — Zero-dependency winmm.dll playback, no extra packages needed
- 🔄 **Carryover Review** — Unknown words get priority placement in the next group
- 📊 **Visual Progress** — Real-time group + global progress + error count
- 🎨 **480×480 Dark UI** — Clean Tkinter native components
- ⌨️ **Full Keyboard Control** — ← Unknown / → Known / Space Pronounce / Enter Continue

### Quick Start

```bash
pip install -r requirements.txt
python build_dict.py          # Build word database
python download_audio.py      # Download pronunciations
python main.py                # Start training
```

### How the Word Database Works

The `build_dict.py` script fetches CET4/CET6 vocabulary from the [KyleBing/english-vocabulary](https://github.com/KyleBing/english-vocabulary) open-source repository:

1. Downloads plain text files from GitHub (fast & reliable)
2. Parses `word\tdefinition` format into SQLite3
3. Enriches with phonetics (UK/US) from JSON sources
4. Produces `dict.db` with ~5000+ words

### How Audio Collection Works

The `download_audio.py` script sources pronunciations from Youdao Dictionary's public API:

1. Reads all word IDs from `dict.db`
2. Downloads MP3s via `http://dict.youdao.com/dictvoice`
3. Multi-threaded (5 workers default) with rate limiting
4. Saves as `audio/{id}.mp3` — auto-skip existing valid files
5. Failed downloads logged to `audio/_failed.json` for retry

### Key Architecture

- **Database** (`database.py`) — SQLite3 CRUD with SRS state management & group completion tracking
- **Audio** (`audio.py`) — Windows MCI API via ctypes, with pygame/playsound fallbacks
- **SRS** (`srs.py`) — 6-level spaced repetition calculator
- **UI** (`ui.py`) — 480×480 Tkinter interface with fade-in animations & group settlement screens

---

<div id="日本語"></div>

## 🇯🇵 日本語

### 概要

**ポケット単語マシン**は、1.54インチ 480×480高精細ディスプレイ搭載の単語暗記デバイスをPC上で1:1に再現するデジタルシミュレーターです。

**エビングハウスの間隔反復システム（SRS）**を内蔵し、CET4/CET6の単語を25語ごとのグループに分けて、ネイティブ発音と即時フィードバックで効率的な暗記を実現します。

### 機能

- 🎯 **25単語グループ制** — 最大25語/グループ、クリア/リトライ機能
- 🧠 **SRSアルゴリズム** — 6段階間隔反復（即時 / 5分 / 30分 / 12時間 / 1日 / 7日）
- 🔊 **Windowsネイティブ音声** — winmm.dllによるゼロ依存再生
- 🔄 **復習キャリーオーバー** — 未習得単語を次グループの先頭に優先配置
- 📊 **視覚的進捗** — グループ+全体進捗+エラー数をリアルタイム表示
- 🎨 **480×480 ダークUI** — Tkinterネイティブコンポーネント
- ⌨️ **フルキーボード操作** — ← 分からない / → 分かる / Space 発音 / Enter 次へ

### クイックスタート

```bash
pip install -r requirements.txt
python build_dict.py          # 単語データベース構築
python download_audio.py      # 発音データダウンロード
python main.py                # トレーニング開始
```

### 単語データベースの仕組み

`build_dict.py` は [KyleBing/english-vocabulary](https://github.com/KyleBing/english-vocabulary) のオープンソースリポジトリからCET4/CET6語彙を取得します：

1. GitHubからプレーンテキストをダウンロード（高速・高信頼）
2. `単語\t定義` 形式を解析しSQLite3に格納
3. JSONソースから発音記号（UK/US）を補完
4. 約5,000+語の `dict.db` を生成

### 音声収集の仕組み

`download_audio.py` は有道辞書の公開APIから発音データを取得します：

1. `dict.db` から全単語IDを読み取り
2. `http://dict.youdao.com/dictvoice` からMP3をダウンロード
3. マルチスレッド（既定5並列）+ レート制限制御
4. `audio/{id}.mp3` として保存（既存有効ファイルは自動スキップ）
5. 失敗分は `audio/_failed.json` に記録され再実行可能

### 主要アーキテクチャ

- **Database** (`database.py`) — SQLite3 CRUD、SRS状態管理、グループ完了追跡
- **Audio** (`audio.py`) — Windows MCI API（ctypes経由）、pygame/playsoundフォールバック
- **SRS** (`srs.py`) — 6段階間隔反復計算
- **UI** (`ui.py`) — 480×480 Tkinterインターフェース、フェードインアニメ、グループ清算画面

---

## 资源来源 · Data Sources

| 资源 Resource | 来源 Source | 用途 Purpose |
|---|---|---|
| CET4/CET6 词库 | [KyleBing/english-vocabulary](https://github.com/KyleBing/english-vocabulary) (GitHub) | 单词 + 音标 + 释义 |
| MP3 发音 | [有道词典 API](http://dict.youdao.com/dictvoice) | 英音/美音朗读 |
| 音频播放 | Windows MCI API (`winmm.dll`) | 零依赖原生播放 |

## 许可证 · License

MIT