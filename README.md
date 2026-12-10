# A Language-Guided Workstation Assistant

### Clarification, Manipulation, and Human-Assisted Recovery in Isaac Sim

An Isaac Sim research prototype that turns natural-language workstation requests into simulated mobile-manipulation tasks. It explores how an assistant can clarify ambiguous instructions, adapt when a user corrects a request, check physical task completion, and recover when a path is blocked.

## Project highlights

- **Clarification and reference resolution:** mug delivery scenarios explore resolving ambiguous object requests and retaining task context.
- **User correction:** a highlighter delivery scenario demonstrates updating the target after the user changes the requested color.
- **Multi-step manipulation:** a banana-and-plate scenario combines object handling, assembly, and delivery.
- **Obstacle-aware navigation:** demonstrations cover a cart and a cart with a visitor chair.
- **Human-assisted recovery:** when the workstation route is blocked, the assistant requests help and resumes delivery after the path is available.

## System outline

The prototype combines a language-driven dialogue and task-dispatch layer with an Isaac Sim scene bridge, navigation and manipulation routines, and physical-state evaluators. The high-level assistant interprets requests and manages recovery; simulation-side logic executes actions and checks conditions such as grasp, release, and delivery.

## Selected demonstrations

These operator-panel videos are edited presentation materials based on the project records.

| Scenario | Video | Preview |
|---|---|---|
| Mug delivery and clarification | [Watch](demos/01-mug-delivery.mp4) | [Preview](demos/01-mug-delivery-poster.png) |
| Highlighter color correction | [Watch](demos/02-highlighter-correction.mp4) | [Preview](demos/02-highlighter-correction-poster.png) |
| Banana and plate delivery | [Watch](demos/03-banana-plate-delivery.mp4) | [Preview](demos/03-banana-plate-delivery-poster.png) |
| Cart obstacle | [Watch](demos/04-obstacle-cart.mp4) | [Preview](demos/04-obstacle-cart-poster.png) |
| Cart and chair obstacles | [Watch](demos/05-obstacle-cart-and-chair.mp4) | [Preview](demos/05-obstacle-cart-and-chair-poster.png) |
| Whiteboard blockage and recovery | [Watch](demos/06-whiteboard-recovery.mp4) | [Preview](demos/06-whiteboard-recovery-poster.png) |

## Repository contents

- src/ — a compact snapshot of the integrated Python and helper scripts.
- demos/ — six selected operator-panel videos and preview images.

This is a portfolio snapshot, not a turnkey simulation package. Isaac Sim, the original scene assets, and the separately configured language-model runtime are not bundled.

## Evaluation notes

The six clips are selected demonstrations after debugging; they are not randomized repeated trials and should not be interpreted as an overall success rate or a general language-understanding accuracy result. Speech examples use prerecorded audio rather than a live microphone. The operator-panel videos are post-processed presentation materials, not recordings of a deployed product.

## 中文简介

这是一个基于 Isaac Sim 的语言引导工位助手研究原型，探索如何把自然语言请求转化为仿真中的移动操作任务，并处理指令澄清、用户更正、物理状态核验、障碍绕行以及请求人工协助后的任务恢复。

仓库仅保留集成代码快照和六段精选演示视频。视频经过后期整理；这些案例用于展示功能，不代表随机重复实验得出的总体成功率。原始运行记录、聊天内容、历史尝试、完整仿真场景资产和模型运行环境未包含在此作品集版本中。
