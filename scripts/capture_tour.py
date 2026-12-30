"""Capture the README with real offline UI events and a disposable journal.

Optional dependency for contributors only. See docs/screenshots.md.
"""
import argparse
from datetime import date
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from firefly.__main__ import server


def capture(page, app, output):
    base = f"http://127.0.0.1:{app.server_port}"
    app.store.clock = lambda: date(2026, 9, 7)
    page.set_default_timeout(7000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: route.continue_()
               if route.request.url.startswith(base + "/") else route.abort())

    def click(label):
        page.get_by_role("button", name=label, exact=True).click()

    def say(line):
        page.locator("#draft").fill(line)
        click("发送")
        expect(page.locator("#draft")).to_have_value("")
        expect(page.locator("#error")).to_be_hidden()

    def new_session():
        click("新对话")
        click("开启新对话")
        expect(page.locator("#messages")).to_be_empty()

    def shot(name, selector=None):
        page.mouse.move(0, 0)
        target = page.locator(selector) if selector else page
        target.screenshot(path=output / (name + ".png"), animations="disabled", caret="hide")
        print(name, flush=True)

    page.goto(base + "/studio")
    page.locator("#assistant-name").fill("晚舟")
    click("生成助手")
    expect(page.locator("#title")).to_have_text("晚舟")
    expect(page.locator("#art")).to_have_attribute("alt", "晚舟的原创头像")
    shot("studio", "#cover")
    click("采用并聊天")
    expect(page.locator("#display-name")).to_have_text("晚舟")
    say("约好明天练自我介绍，完成后吃蛋糕卷")
    expect(page.locator("#pending")).to_contain_text("2026-09-08")
    say("刚才日期说错了，是后天，其他不变。")
    expect(page.locator("#pending")).to_contain_text("2026-09-09")
    click("记下约定")
    expect(page.locator("#tasks")).to_contain_text("练自我介绍")
    say("明天和后天分别有哪些待办？")
    expect(page.locator("#messages")).to_contain_text("2026-09-09 · 练自我介绍")
    shot("journal")

    app.store.clock = lambda: date(2026, 9, 9)
    page.reload()
    expect(page.locator("#tasks")).to_contain_text("今天")
    click("完成")
    click("确认完成")
    expect(page.locator("#tasks")).to_contain_text("往日记录")
    new_session()
    say("上次说好吃什么？")
    expect(page.locator("#messages")).to_contain_text("蛋糕卷")
    shot("recall", "#messages")

    say("今天面试没过，有点难过")
    click("只倾听")
    expect(page.locator(".proposal")).to_contain_text("1 段支持")
    new_session()
    say("又失败了，真沮丧")
    click("只倾听")
    click("预览并确认")
    expect(page.locator("#modal")).to_contain_text("受挫时")
    shot("preference", "#modal")
    click("确认采用")
    expect(page.locator("#version")).to_contain_text("v1")

    page.goto(base + "/plans")
    page.locator("#goal").fill("准备一次五分钟的项目答辩")
    click("生成草稿")
    click("确认草稿")
    click("确认采用")
    click("记录完成")
    page.locator("#evidence").fill("已选定改期案例，整理了两张演示截图。")
    click("确认完成")
    expect(page.locator("#version")).to_contain_text("已完成 1 步")
    page.locator("#goal").fill("剩下的只做两步，先演练再复盘，每步十分钟")
    click("生成调整草稿")
    expect(page.locator("#kicker")).to_contain_text("计划调整")
    expect(page.locator("#steps li")).to_have_count(3)
    page.get_by_text("查看完成记录", exact=True).click()
    expect(page.locator("#steps")).to_contain_text("两张演示截图")
    shot("plan", "main")
    if errors:
        raise RuntimeError(errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "tmp" / "tour")
    parser.add_argument("--channel", choices=["chrome", "msedge", "chromium"])
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory() as tmp, patch.dict(os.environ, FIREFLY_BASE_URL="", FIREFLY_API_KEY=""), \
            server(0, Path(tmp) / "journal.sqlite3") as app, sync_playwright() as pw:
        thread = Thread(target=app.serve_forever, daemon=True)
        thread.start()
        try:
            with pw.chromium.launch(channel=args.channel, headless=True) as browser:
                page = browser.new_page(viewport={"width": 1060, "height": 896},
                                        device_scale_factor=1.5, locale="zh-CN")
                capture(page, app, args.output)
        finally:
            app.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
