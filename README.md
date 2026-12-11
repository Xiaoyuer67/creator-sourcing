# creator-sourcing

从 OOC、Zeta 的公开作品列表发现创作者，按作品样本判断画风和内容尺度，核对作者公开的 Discord、邮箱和社交账号，导出可联系的作者名单。

**[下载最新版 creator-sourcing.skill](https://github.com/Xiaoyuer67/creator-sourcing/releases/latest/download/creator-sourcing.skill)** · [版本记录](https://github.com/Xiaoyuer67/creator-sourcing/releases)

## 安装

`.skill` 是 ZIP 格式。解包后，把 `creator-sourcing/` 目录放到对应位置：

| 客户端 | 用户级 skill 目录 |
| --- | --- |
| omp | `~/.omp/agent/skills/` |
| Claude Code | `~/.claude/skills/` |

Claude Code 也可以用 [skills CLI](https://skills.sh/docs) 安装和更新：

```sh
npx skills add Xiaoyuer67/creator-sourcing --skill creator-sourcing -a claude-code -g
npx skills update -g creator-sourcing
```

手动安装的用户更新时，下载新版并替换 skill 目录。不要替换本机的 `~/.local/share/creator-sourcing/creators.db`；它保存已抓过的作者和人工核对结果。

## 试用

需要 Python 3.10 或更新版本；导出 Excel 需要 `openpyxl`。可以在 omp 或 Claude Code 里说：

> 用 creator-sourcing 从 OOC 找 10 位新作者。只收录有公开联系渠道的作者，正常优先、擦边备选，排除露骨、血腥和存疑的记录，导出 Excel。

抓取公开资料不需要 Discord 机器人令牌。只有需要和自己的 Discord 成员名单匹配时，才使用有权限的机器人或管理员导出的 CSV。飞书交付直接导入原始 `.xlsx`，使用操作者已有权限的飞书账号。

[查看完整 skill](skills/creator-sourcing/SKILL.md)
