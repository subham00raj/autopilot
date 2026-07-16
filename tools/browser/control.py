
async def scrape(url: str, timeout: int = 5000):
    async with Stealth().use_async(async_playwright()) as p:
        browser = await p.chromium.launch(headless=os.getenv("HEADLESS", "true").lower() == "true")
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(url, wait_until="domcontentloaded")
        await page.wait_for_timeout(timeout)
        client = await context.new_cdp_session(page)
        ax_tree = await client.send("Accessibility.getFullAXTree")
        compacted = compact_ax_tree(ax_tree)
        await browser.close()
        return ax_tree, compacted


async def main():
    ax_tree, compacted = await scrape("https://www.amazon.com")
    with open("accessibility_tree.json", "w", encoding="utf-8") as f:
        json.dump(ax_tree, f, indent=2, ensure_ascii=False)
    with open("accessibility_tree_compact.txt", "w", encoding="utf-8") as f:
        f.write(compacted["text"])

    with open("accessibility_tree_refs.json", "w", encoding="utf-8") as f:
        json.dump(compacted["refs"], f, indent=2, ensure_ascii=False)

if __name__ == "__main__":
    asyncio.run(main())