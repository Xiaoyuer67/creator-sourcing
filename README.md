# creator-sourcing

从 OOC、Zeta 的公开作品列表发现创作者（每次只抓没抓过的新作者），判断画风和黄暴尺度（排除色情露骨、血腥暴力），找作者公开的 Discord 社群链接和个人账号，和自己的 Discord 社群成员去重，导出给代理用的 Excel 名单。

**[下载最新版 creator-sourcing.zip](https://github.com/Xiaoyuer67/creator-sourcing/releases/latest/download/creator-sourcing.zip)** · [版本记录](https://github.com/Xiaoyuer67/creator-sourcing/releases)

## 安装

下载的是标准 skill 压缩包，里面是 `creator-sourcing/` 文件夹（`SKILL.md` + `references/` + `scripts/`）。解压后把整个文件夹放到对应位置；也可以直接在 Claude 的 设置 → 功能（Skills）里上传这个 zip：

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

> 用 creator-sourcing 从 OOC 找 20 位新作者，判一下画风和黄暴尺度，找他们的 Discord，和我们社群去重，把有 Discord、不在群、没发过的导出来给代理。

抓取公开资料不需要 Discord 机器人令牌。和社群去重需要社群机器人的令牌：在自己的终端里 `export DISCORD_BOT_TOKEN=...`，不要贴进对话，也不要写进文件；没有令牌时可以用管理员导出的成员 CSV。导出默认是 Excel，需要时可以再导入飞书表格。

[查看完整 skill](skills/creator-sourcing/SKILL.md)
