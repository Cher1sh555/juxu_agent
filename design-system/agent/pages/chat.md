# 居序 Agent · Chat 页面设计覆盖

> 本文件覆盖 `design-system/agent/MASTER.md`；冲突时以本文件为准。
> 页面实现：`frontend/index.html`（单文件，无构建步骤）。

## 1. 页面目标

一段生活琐事输入 → 拆成 N 个任务 → 状态实时推进 → 合成一份可执行方案。
视觉要传达：**冷静、可靠、克制**，而不是"很会聊天的机器人"。

信息架构（自上而下）：

```
品牌头（名称 + 一句话定位）
对话流（空态示例 → 用户气泡 → 拆解卡片 → 最终答案）
输入区（多行输入 + 发送 + 键盘提示）
```

## 2. 布局规则

| 项 | 规则 |
|---|---|
| 内容宽度 | `min(860px, 100%)`，居中；≥640px 显示左右 1px 分隔线 |
| 纵向结构 | 头部粘性（`position: sticky`）+ 对话流滚动 + 输入区粘底 |
| 内边距 | 桌面 20–24px，移动端 12–16px；输入区底部叠加 `env(safe-area-inset-bottom)` |
| 断点 | 375 / 640 / 1024 / 1440；小于 640px 去掉外框分隔线 |
| 滚动 | 仅对话流滚动；发送后自动滚到底部 |

## 3. 设计令牌（实现值）

### 3.1 颜色

| Token | Light | Dark | 用途 |
|---|---|---|---|
| `--color-primary` | `#0D9488` | `#14B8A6` | 品牌、聚焦、进行中 |
| `--color-on-primary` | `#000000` | `#000000` | 主色上的文字 |
| `--color-accent` | `#EA580C` | `#F97316` | 唯一强 CTA（发送） |
| `--color-on-accent` | `#000000` | `#000000` | CTA 文字 |
| `--color-background` | `#F0FDFA` | `#052E2B` | 页面底色 |
| `--color-surface` | `#FFFFFF` | `#0B3B36` | 卡片 / 气泡 |
| `--color-foreground` | `#134E4A` | `#F0FDFA` | 正文 / 用户气泡底 |
| `--color-muted` | `#E8F1F4` | `#134E4A` | 标签、任务行底 |
| `--color-muted-foreground` | `#475569` | `#A7C9C6` | 次要文字（≥4.5:1） |
| `--color-line` | `#D9E7E4` | `#1F5A55` | 分隔线、输入框描边 |
| `--color-destructive` | `#DC2626` | `#F87171` | 失败 / 错误 |
| `--color-ring` | `#0D9488` | `#5EEAD4` | 键盘聚焦环 |
| `--focus-ring` | `rgba(13,148,136,.32)` | `rgba(94,234,212,.32)` | 输入聚焦光晕 |

### 3.2 场景色（仅作为小圆点，不承载唯一信息）

| 场景 | Token | 值 |
|---|---|---|
| 饮食 meal | `--scene-meal` | `#EA580C` |
| 打包 pack | `--scene-pack` | `#0D9488` |
| 自查 repair | `--scene-repair` | `#DC2626` |
| 文档 doc | `--scene-doc` | `#2563EB` |
| 日程 schedule | `--scene-schedule` | `#7C3AED` |

标签文字始终使用中性色，圆点只做辅助识别，避免低对比彩色文字。

### 3.3 任务状态

| 状态 | Token | 值 | 文案 |
|---|---|---|---|
| 排队 | `--status-pending` | `#64748B` | 排队中 |
| 处理中 | `--status-running` | `#0D9488` | 处理中 |
| 完成 | `--status-success` | `#0F766E` | 完成 |
| 失败 | `--status-failed` | `#DC2626` | 失败 |
| 跳过 | `--status-skipped` | `#94A3B8` | 跳过 |

### 3.4 间距 / 圆角 / 阴影 / 字号 / 动效

- 间距：4 / 8 / 16 / 24 / 32 / 48（`--space-xs…--space-2xl`）
- 圆角：`--radius-sm 8` / `--radius 12` / `--radius-lg 14` / `--radius-pill 999`
- 阴影：`--shadow-sm 0 1px 2px rgba(0,0,0,.05)`、`--shadow-md 0 4px 12px rgba(19,78,74,.08)`
- 字号：12（辅助）/ 13（标签）/ 14（正文）/ 16（标题）/ 20（空态标题）
- 行高：正文 1.75，标题 1.35
- 动效：`--dur 200ms`、`--dur-slow 280ms`、`--ease cubic-bezier(.2,.8,.2,1)`
- 字体：`"Plus Jakarta Sans", "Noto Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif`
  （离线时自动回退系统中文黑体，不阻塞渲染）

## 4. 组件规范

### 4.1 品牌头

- 图形标：24–28px 线性 SVG（三条渐短横线 + 8px 圆角外框），`aria-hidden="true"`。
- 名称 16px / 600；副标题 12px / muted，单行截断。
- 粘性头部背景使用页面底色 + 8px 模糊，保证滚动时不透字。

### 4.2 消息气泡

| 变体 | 规格 |
|---|---|
| bot | `--color-surface` 底，1px `--color-line` 边，14px 圆角，`--shadow-sm`，最大宽 80%，内边距 12/14，正文 14px/1.75 |
| user | `--color-foreground` 底，`#F0FDFA` 字，14px 圆角，右对齐，最大宽 80% |
| error | `--color-destructive` 1px 边 + 5% 背景，图标 16px |
| typing | 三个 6px 圆点，1.1s 依次呼吸，附「正在拆解…」文字 |

进入动效：`opacity 0→1`、`translateY(6px)→0`，240ms；`prefers-reduced-motion` 下关闭。

### 4.3 场景标签（命中）

中性底 chip，12px 文字，圆点 6px 使用场景色；结构 `圆点 + 命中：饮食`。
不使用 emoji，不把彩色文字作为唯一识别方式。

### 4.4 拆解卡片

- 外层与 bot 气泡同底，顶部 1px 分隔 + 12px 内边距。
- 标题行：左「已拆成 N 件事」，右「同层并行」提示（12px muted）。
- 任务行：40px 高，`18px 图标 + 场景名 + 右侧状态`，底 `--color-muted`，圆角 8px。
- 图标与状态文案同步变化，颜色不是唯一状态信号。

### 4.5 输入区

- textarea：高 52px，12px 圆角，1px `--color-line`，聚焦时主色描边 + 3px 光晕。
- 发送按钮：88×48px，`--color-accent` 底 + 黑色文字（对比 5.0:1），禁用时 55% 透明且 `cursor: not-allowed`。
- 键盘提示 12px muted：`Enter 发送 · Shift+Enter 换行`。
- 空态示例 chip 可点击填入输入框（不直接发送），可 Tab 聚焦。

## 5. 交互与状态流

1. 发送：清空输入 → 禁用按钮 → 显示 typing 气泡 → `aria-busy="true"`。
2. `plan`：渲染拆解卡片，任务默认「排队中」。
3. `task`：按 `status` 更新图标/文案/颜色。
4. `final`：移除 typing 气泡，追加答案（含命中标签）。
5. `error` / 流失败：错误气泡；流失败回退一次性 `/api/chat`。
6. 结束：恢复按钮、`aria-busy="false"`、输入框重新聚焦。
7. 会话：`localStorage` 保存 `juxu_session_id`，刷新后延续上下文。

## 6. 无障碍

- 对话流 `role="log"` + `aria-live="polite"`；流式期间 `aria-busy`。
- 装饰性 SVG 一律 `aria-hidden="true"`；发送按钮有可读名称。
- 正文与次要文字对比度 ≥4.5:1；聚焦环 3px 且不被遮挡。
- 主要点击目标 ≥44px（按钮 48px，示例 chip 整块可点）。
- 支持 `prefers-reduced-motion`；不依赖颜色单独表达状态。

## 7. 明令禁止

- 用 emoji 当结构图标；散落硬编码色值（必须走 token）。
- hover 时位移/缩放导致布局抖动；低对比灰字；无可见聚焦态。
- 在首屏堆营销模块——这是工作台，不是落地页。
