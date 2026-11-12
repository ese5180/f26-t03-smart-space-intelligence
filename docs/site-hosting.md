# 接线网页部署记录

2026-11-11 已通过 Sites 发布，平台返回 `succeeded`。

- 在线地址：https://ese5180-audio-wiring.affablejellyfish1.chatgpt.site
- 当前访问范围：所有者私有，需要登录创建网站时的 ChatGPT 账号。访问权限与 GitHub 登录无关。
- 页面功能：XIAO Sense 音频节点接线、引脚表、供电说明、点击/悬停高亮导线。
- 本仓库中的网页源文件：`docs/wiring.html`。
- 静态图源文件：`docs/assets/wiring.png`、`docs/assets/wiring.svg`。

GitHub 仓库继续保持私有。当前 GitHub Free 账号的私有仓库不能直接启用 GitHub Pages，因此采用独立 Sites 托管。[GitHub 官方说明](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages)

## 网站标识

这些是部署标识，不是认证凭据。后续更新应复用本网站，不要重复创建。

| 项目 | 值 |
|---|---|
| Site project_id | `appgprj_6af5078b63208191b6ce8c694603bff7` |
| 发布版本 | 第 1 版 |
| saved version_id | `appgprj_6af5078b63208191b6ce8c694603bff7~appgver_4d0e1defd9388191a1741ac302b467b1` |
| deployment_id | `appgdep_6af507d143348191b69f566e73571ce6` |
| 部署源提交 | `f678b073f5b0ad33d2d952f19643c27c835986d9`，属于 Sites 的独立源仓库 |
| 本机网站源目录 | `/Users/master/ESE5180/Final_Project/audio_wiring_site` |
| 网站配置 | 上述目录的 `.openai/hosting.json` |
| 静态发布目录 | 上述目录的 `dist/` |

## 后续更新

1. 在本音频 GitHub 仓库编辑 `docs/wiring.html`，验证接线与交互，并提交/推送改动。
2. 将该 HTML 复制为网站源目录中的 `dist/index.html`；需要更新静态图时同步到 `dist/assets/`。
3. 使用 Sites 技能读取现有网站状态，获取同一 project_id 的短期源仓库写入凭据，通过源工作流提交、打包并发布新版本。
4. 等部署状态成功后再记录对应版本。网站地址通常不变，README 无需每次改链接。

只更新 GitHub 文件不会自动重新发布 Sites 网站；网页变更需要执行上述部署步骤。访问范围保持现有私有设置，若需要供队友访问，再单独调整网站共享权限。

发布包只包含接线 HTML 和静态图片；不包含 Zephyr 固件、录音、GitHub 认证或电脑上的其他文件。短期部署凭据未写入磁盘或提交到仓库。
