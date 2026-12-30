# 参与开发流萤手账

遇到问题，用[故障模板](.github/ISSUE_TEMPLATE/bug_report.md)写下能重现问题的最短步骤。想加功能，用[需求模板](.github/ISSUE_TEMPLATE/feature_request.md)举一个现在做不到的例子。请用虚构内容代替私人对话，别上传数据库、Cookie、密钥或 `.env`。

## 在本机复现

离线版只需带 SQLite 的 Python 3.9 或更高版本。在仓库根目录运行下面的命令，测试记录会存到单独的数据库。

```sh
python -m firefly --offline --db local/dev.sqlite3
```

打开[手账](http://127.0.0.1:8765/)，发送「约好明天校对简历，完成后喝茶」。看到草稿后说「日期改到后天」，核对日期和奖励，再点「记下约定」。按 Ctrl+C 停止服务。复测时沿用同一浏览器、地址和数据库。

改角色时，从[助手工坊](http://127.0.0.1:8765/studio)创建两个助手，切换后检查备忘和约定是否各自保留。[工坊说明](docs/studio.md)介绍了角色来源、同名处理和导出范围。

## 按改动选择检查

- **手账、角色或计划**　运行 `python -S -m unittest discover -s tests`。修复问题时，在 `tests/` 补一个能重现原问题的用例。
- **网页交互**　在浏览器走一遍改动涉及的操作。请求重试和头像另有测试，运行 `node --test tests/transport.test.cjs tests/portrait.test.cjs`。
- **场景回放**　按[复现步骤](docs/field-trials.md#在本地重放)核对两组结果。`--verify` 也会比对已知失败。结果变动时，请列出场景编号，说明哪些修好了、哪些退化了。
- **模型和训练数据**　按需查阅[模型接入](docs/voice.md)、[旧服务联调](docs/legacy-bridge.md)、[训练输入预检](docs/sft-input.md)和[模型评估](docs/eval-integrity.md)。预检只核对数据，不能证明训练效果。
- **文档**　打开改过的链接，试跑涉及的示例。若改了报告或头像图集的生成逻辑，按 [CI 工作流](.github/workflows/companion.yml)重新生成并检查差异。

CI 使用 Python 3.11 和 Node.js 22。当前的[候选策略](docs/research.md)新增了误追问，CI 会检查它是否仍被拦下。`python -S -m evaluation.release --enforce --output tmp/check-release.json` 应返回 2，报告中 `status` 应为 `blocked`，`decision.blocked` 应包含 `no_new_intrusion`。

## 提交改动

从自己的分支发起 [Pull Request](.github/PULL_REQUEST_TEMPLATE.md)。提交信息可用 `fix:`、`feat:`、`docs:` 或 `chore:` 开头。写清用户能看到的变化、验证命令和结果，注明哪些检查没跑及原因。路径请用 `pathlib.Path` 构造，涉及中文文件时显式指定 UTF-8。
