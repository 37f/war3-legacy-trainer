# Warcraft III Legacy 修改器

当前版本 **v0.3.0**，适配 **Warcraft III Legacy 1.29.2.9231 x86**。Windows x64 单文件 EXE 内含 x86 连接助手。

- [GitHub 发布页](https://github.com/37f/war3-legacy-trainer/releases/tag/v0.3.0)
- [下载 Windows EXE](https://github.com/37f/war3-legacy-trainer/releases/download/v0.3.0/War3LegacyTrainer-v0.3.0.exe)
- [源码 ZIP](https://github.com/37f/war3-legacy-trainer/releases/download/v0.3.0/War3LegacyTrainer-v0.3.0-source.zip) · [在线源码](source/)
- [中文使用说明](source/使用说明.md) · [更新内容与验证范围](releases/v0.3.0/LEGACY_RELEASE_NOTES_ZH.md) · [SHA-256](https://github.com/37f/war3-legacy-trainer/releases/download/v0.3.0/SHA256SUMS.txt)

## 主要功能

- 玩家资源、英雄等级和永久三围、技能点、生命魔法补满，以及原生升级动画。
- 按鼠标地面坐标复制、阵型复制和瞬移。建筑瞬移按占地网格对齐。
- 选中单位爆炸、开图和关图、无敌与取消无敌、冷却重置、背包编辑、技能和部队操作。
- 从中文目录选择单位、物品和技能，支持读取选定地图的自定义对象资料。
- `Ctrl+F+H` 将指定玩家的原英雄复活到鼠标地面落点。

## 启动

从 `E:\Games\Warcraft III (Legacy)` 启动 **1.29.2.9231** 并进入单机地图，再运行 EXE 并点击「连接 Legacy 1.29.2」。快捷键默认关闭，启用后仅在游戏前台生效。

连接时会校验游戏版本和原生接口。源码中的 [验证记录](source/VERIFICATION.json) 记录了构建、测试和实际对局验证的范围。

## 历史版本

[v0.2.0-Test 发布页](https://github.com/37f/war3-legacy-trainer/releases/tag/v0.2.0-test) · [该版本的已知问题](releases/v0.2.0/LEGACY_KNOWN_ISSUES_ZH.md) · [重制版 FullClone 项目](https://github.com/37f/war3-reforged-trainer-fullclone)
