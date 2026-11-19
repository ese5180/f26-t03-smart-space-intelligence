# 接线网页部署记录

2026-11-11 已通过 Sites 发布第 2 版，平台返回 `succeeded`；按用户要求将网站从私有改为公开。

- 在线地址：https://ese5180-audio-wiring.affablejellyfish1.chatgpt.site/wiring.html
- 当前访问范围：`public`，任何人持链接即可访问，无需 ChatGPT 或 GitHub 账号。
- 平台自动将 `/wiring.html` 重定向为 `/wiring`；两种链接均可打开同一接线网页。
- 页面功能：XIAO Sense 音频节点接线、引脚表、供电说明、点击/悬停高亮导线。
- 本仓库中的网页源文件：`docs/wiring.html`。
- 静态图源文件：`docs/assets/wiring.png`、`docs/assets/wiring.svg`。

GitHub 仓库继续保持私有。当前 GitHub Free 账号的私有仓库不能直接启用 GitHub Pages，因此采用独立 Sites 托管。[GitHub 官方说明](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages)

## 网站标识

这些是部署标识，不是认证凭据。后续更新应复用本网站，不要重复创建。

| 项目 | 值 |
|---|---|
| Site project_id | `appgprj_6af5078b63208191b6ce8c694603bff7` |
| 发布版本 | 第 2 版 |
| saved version_id | `appgprj_6af5078b63208191b6ce8c694603bff7~appgver_726c76f5418481918fc2d1af9ff9a126` |
| deployment_id | `appgdep_6af508bd41108191a5dad2920980efea` |
| 部署源提交 | `c779d87347ad9f6524d39662d104a6d6fb778273`，属于 Sites 的独立源仓库 |
| 本机网站源目录 | `/Users/master/ESE5180/Final_Project/audio_wiring_site` |
| 网站配置 | 上述目录的 `.openai/hosting.json` |
| 静态发布目录 | 上述目录的 `dist/` |

## 后续更新

1. 在本音频 GitHub 仓库编辑 `docs/wiring.html`，验证接线与交互，并提交/推送改动。
2. 将该 HTML 同时复制为网站源目录中的 `dist/index.html` 和 `dist/wiring.html`；需要更新静态图时同步到 `dist/assets/`。
3. 使用 Sites 技能读取现有网站状态，获取同一 project_id 的短期源仓库写入凭据，通过源工作流提交、打包并发布新版本。
4. 等部署状态成功后再记录对应版本。网站地址通常不变，README 无需每次改链接。

只更新 GitHub 文件不会自动重新发布 Sites 网站；网页变更需要执行上述部署步骤。后续更新保持用户已要求的公开访问设置。

## 公开访问验证

- 网站访问配置已返回 `access_mode: public`。
- 发布第 2 版成功。
- 使用未携带 Cookie 或登录凭据的 HTML 请求访问 `/wiring.html`，最终返回 HTTP 200；响应包含网页标题、接线表和交互脚本。
- 浏览器打开该路径也可正常显示接线网页，平台最终地址为 `/wiring`。

发布包只包含接线 HTML 和静态图片；不包含 Zephyr 固件、录音、GitHub 认证或电脑上的其他文件。短期部署凭据未写入磁盘或提交到仓库。
