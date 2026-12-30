# 首页截图怎么拍

[回到首页](../README.md) · [打开截图脚本](../scripts/capture_tour.py)

五张图来自一次完整的离线操作。脚本新建临时 SQLite 数据库，用真实浏览器经过页面按钮和 HTTP 服务写入记录，不读取日常手账。为复现相对日期，把测试时钟固定在 2026 年 9 月 7 日和 9 日。截图使用中文界面，页面状态由程序生成。

| 截图 | 拍摄前的操作 |
| --- | --- |
| [助手工坊](screenshots/studio.png) | 输入「晚舟」，生成第一版预览，保留开场白和头像。 |
| [约定手账](screenshots/journal.png) | 先约明天练自我介绍，再改到后天。确认后询问两天的待办。 |
| [新对话](screenshots/recall.png) | 前进两天，点完成并确认，新开对话询问上次的奖励。 |
| [调整偏好](screenshots/preference.png) | 在两段对话中对受挫回复选择「只倾听」，打开「预览并确认」。 |
| [计划修订](screenshots/plan.png) | 登记选题成果，将余下步骤改成两次各十分钟的练习。展开之前的完成记录。 |

## 重新拍摄

下面的依赖只用于截图。在独立 Python 环境中安装 Playwright，使用已有 Chrome 和中文字体。命令在仓库根目录运行。

```sh
python -m pip install playwright
python scripts/capture_tour.py --channel chrome
```

如果用 Edge，传 `--channel msedge`。也可运行 `python -m playwright install chromium` 后省略 `--channel`。脚本默认输出到 `tmp/tour/`。在桌面和手机宽度下核对文字、日期、角色名，以及是否意外截断。确认后再复制到 `docs/screenshots/`，同时更新中英文图注。字体与浏览器版本可能影响换行和图片大小。
