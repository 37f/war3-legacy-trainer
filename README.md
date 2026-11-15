# Warcraft III Legacy 修改器

本仓库专门发布 **Warcraft III Legacy 1.29.2.9231 x86** 修改器，与[重制版FullClone](https://github.com/37f/war3-reforged-trainer-fullclone)独立。

## 当前版本：v0.2.0-Test

- **[发布页及全部下载](https://github.com/37f/war3-legacy-trainer/releases/tag/v0.2.0-test)**
- **[Windows单文件EXE](https://github.com/37f/war3-legacy-trainer/releases/download/v0.2.0-test/War3LegacyTrainer-v0.2.0-Test.exe)**
- [原始完整源码ZIP](https://github.com/37f/war3-legacy-trainer/releases/download/v0.2.0-test/War3LegacyTrainer-v0.2.0-Test-source.zip)
- [中文使用说明](releases/v0.2.0/LEGACY_USAGE_ZH.md) · **[已知问题与适配限制](releases/v0.2.0/LEGACY_KNOWN_ISSUES_ZH.md)**
- [源码目录](source/) · [发布校验和](releases/v0.2.0/SHA256SUMS-LEGACY-v0.2.0-PUBLISHED.txt)

## 功能

- 玩家金币、木材、已用人口、人口上限，Ctrl+L增加金币木材。
- Ctrl+空格补满选中单位生命魔法。
- Ctrl+Q默认英雄每次升1级，可勾选自定义等级；Alt+Q默认永久三围各加2，可勾选自定义。
- Ctrl+B复制、Ctrl+A复制给自己、Ctrl+N大量复制，支持自己／源玩家／指定玩家归属。
- Ctrl+U+8替换单位，默认ID为zhyd。
- F5读取／刷新，三页白色标签界面。快捷键默认关闭，仅在已连接的Legacy游戏前台生效。

## 已知问题

这是原有v0.2.0成品的独立发布，**不是修复版**：某些普通单位复制仍可能提示部分技能未复制；复制落点仍在源单位附近；英雄升级缺少原生升级特效。v0.2.1修复未完成，未打包。详见上方已知问题文档。

默认游戏路径固定为`E:\Games\Warcraft III (Legacy)\Warcraft III.exe`，没有路径选择器。要求游戏EXE精确SHA-256匹配`3f2ed0120d80578bf07e4423296dade1adfb959d59a2d20a7584224559570eed`。外壳Windows x64、内含x86助手，无需安装Python；不包含游戏、地图或存档。更换游戏补丁不能套用原地址。

## 迁移与验证

2026-11-15从原FullClone仓库独立发布，现有EXE与源码ZIP字节不变，没有重新编译或操作游戏。33个源码文件按原清单逐个核对；历史测试和离线UI核对的范围见发布附件，不表示后来反馈的问题已修复。源码内原README和验证记录为当时构建文档，当前限制以已知问题文档为准。

EXE SHA-256：`3902e2747b4bf9f7cb550cfe1d699daf99e620620209b2924f22ff854589ea06`

源码ZIP SHA-256：`11a8fa1473bfadaf9340ee10e99f9a9af6e6be5bf5d197b58e4db00bb24d899b`
