import argparse
import asyncio
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, async_playwright
from playwright.async_api import TimeoutError as PlaywrightTimeout

ROOT = Path(__file__).resolve().parent.parent
DEBUG_PNG = ROOT / "crawl" / "debug.png"
DEFAULT_OUT = ROOT / "crawl" / "map.new.json"
SKIPPED = {"#Home", "#Admin", "#Stream", "#Calendar", "#Activities", "#Preferences", "#About"}
ENTITY_ROUTE = re.compile(r"^#[A-Z][A-Za-z]+$")

READY_JS = """
() => {
  const skipped = ['#Home', '#Admin', '#Stream', '#Calendar', '#Activities'];
  const routes = [...document.querySelectorAll('a[href^="#"]')]
    .map(a => a.getAttribute('href') || '')
    .filter(h => /^#[A-Z][A-Za-z]+$/.test(h) && !skipped.includes(h));
  return new Set(routes).size >= 2;
}
"""

STATE_JS = """
() => ({
  url: location.href,
  title: document.title,
  anchors: document.querySelectorAll('a').length,
  hashAnchors: [...document.querySelectorAll('a[href^="#"]')].map(a => a.getAttribute('href')).slice(0, 40),
  buttons: [...document.querySelectorAll('button')].map(b => (b.textContent || '').trim()).slice(0, 10),
  inputs: [...document.querySelectorAll('input')].map(i => ({name: i.name || i.id, type: i.type, filled: !!i.value})),
  text: document.body.innerText.slice(0, 200),
})
"""

NAV_JS = """
() => [...document.querySelectorAll('a[href^="#"]')]
  .map(a => ({label: (a.textContent || '').replace(/\\s+/g, ' ').trim(), route: a.getAttribute('href')}))
  .filter(x => x.label && x.route)
"""

LIST_JS = """
() => {
  const clean = el => (el.textContent || '').replace(/\\s+/g, ' ').trim();
  const heads = [...document.querySelectorAll('.list-container table thead th')]
    .filter(th => !th.querySelector('input[type=checkbox]'));
  const named = heads.filter(th => th.dataset.name);
  return {
    columns: (named.length ? named : heads).map(clean).filter(Boolean),
    actions: [...document.querySelectorAll('.page-header a.btn, .page-header button.btn')]
      .map(clean).filter(Boolean),
    record: [...document.querySelectorAll('.list-container tbody a[href]')]
      .map(a => a.getAttribute('href') || '')
      .find(h => /\\/view\\//.test(h)) || '',
  };
}
"""

FORM_JS = """
() => [...document.querySelectorAll('#main .cell[data-name]')].map(cell => {
  const label = cell.querySelector('.control-label, label');
  const text = ((label && label.textContent) || '').replace(/\\s+/g, ' ').replace('*', '').trim();
  const dropdowns = cell.querySelectorAll('.selectize-control').length;
  const plain = [...cell.querySelectorAll('textarea, input:not([type=hidden])')]
    .filter(c => !c.closest('.selectize-control'));
  const native = cell.querySelector('select:not(.selectized)');
  let kind = 'composite';
  if (cell.querySelector('[data-action="selectLink"]')) kind = 'link';
  else if (cell.querySelector('.date-picker-btn')) kind = 'date';
  else if (!plain.length && (dropdowns || native)) kind = 'dropdown';
  else if (plain.length === 1 && !dropdowns) {
    kind = plain[0].tagName === 'TEXTAREA' ? 'textarea' : (plain[0].type || 'text');
  }
  const options = native
    ? [...native.options].map(o => o.text.trim()).filter(Boolean).slice(0, 20)
    : [];
  const required = !!cell.querySelector('.required-sign') || cell.classList.contains('required')
    || !!(label && (label.classList.contains('required') || (label.textContent || '').includes('*')));
  return {name: cell.dataset.name, label: text, required, kind, options};
}).filter(f => f.label)
"""

RECORD_JS = """
() => {
  const clean = el => (el.textContent || '').replace(/\\s+/g, ' ').trim();
  const seen = el => !!el.getClientRects().length;
  return {
    buttons: [...document.querySelectorAll('.detail-button-container .btn')]
      .filter(seen).map(clean).filter(Boolean),
    panels: [...document.querySelectorAll('#main .panel-title, #main .nav-tabs a')]
      .filter(seen).map(clean).filter(Boolean),
  };
}
"""


def pick_entities(links: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    seen: set[str] = set()
    picked: list[dict[str, str]] = []
    for link in links:
        route = link["route"]
        if route in seen or route in SKIPPED or not ENTITY_ROUTE.match(route):
            continue
        seen.add(route)
        picked.append(link)
    return picked[:limit]


async def quiet(page: Page) -> None:
    try:
        await page.wait_for_load_state("networkidle", timeout=5000)
    except PlaywrightTimeout:
        pass


async def open_route(page: Page, route: str, selector: str) -> None:
    await page.evaluate("(h) => { location.hash = h; }", route)
    try:
        await page.wait_for_selector(selector, timeout=8000)
    except PlaywrightTimeout:
        return
    await quiet(page)
    await asyncio.sleep(0.3)


async def login(page: Page, url: str) -> None:
    for _ in range(3):
        await page.goto(url, wait_until="domcontentloaded")
        await quiet(page)
        button = page.get_by_role("button", name="Login", exact=True)
        if await button.count():
            await button.click()
        try:
            await page.wait_for_function(READY_JS, timeout=15_000)
        except PlaywrightTimeout:
            continue
        await quiet(page)
        return
    await page.screenshot(path=str(DEBUG_PNG))
    state = await page.evaluate(STATE_JS)
    print("no entity links appeared after login")
    print(json.dumps(state, indent=2, ensure_ascii=False))
    print(f"screenshot: {DEBUG_PNG}")
    raise SystemExit(1)


async def read_menu(page: Page, trigger: str, item: str) -> list[str]:
    button = page.locator(f"{trigger}:visible").first
    try:
        if not await button.count():
            return []
        await button.click(timeout=3000)
        await asyncio.sleep(0.4)
        texts = await page.locator(f".dropdown-menu:visible {item}").all_inner_texts()
        await page.keyboard.press("Escape")
    except PlaywrightError:
        return []
    cleaned = [re.sub(r"\s+", " ", t).strip() for t in texts]
    return list(dict.fromkeys(t for t in cleaned if t))


async def read_dropdowns(page: Page) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    cells = page.locator("#main .cell[data-name]")
    for i in range(await cells.count()):
        cell = cells.nth(i)
        control = cell.locator(".selectize-control:visible").first
        try:
            if not await control.count():
                continue
            name = await cell.get_attribute("data-name", timeout=3000) or ""
            await control.click(timeout=3000)
            await asyncio.sleep(0.4)
            options = await page.locator(".selectize-dropdown:visible .option").all_inner_texts()
            await page.keyboard.press("Escape")
        except PlaywrightError:
            continue
        found[name] = [o.strip() for o in options if o.strip()][:20]
    return found


async def read_form(page: Page, route: str) -> list[dict[str, Any]]:
    await open_route(page, route + "/create", "#main .cell[data-name]")
    fields: list[dict[str, Any]] = await page.evaluate(FORM_JS)
    dropdowns = await read_dropdowns(page)
    for field in fields:
        options = dropdowns.get(field["name"])
        if options:
            field["options"] = options
    return fields


async def read_list(page: Page, route: str) -> dict[str, Any]:
    await open_route(page, route, ".list-container thead th, .list-container .no-data")
    listing: dict[str, Any] = await page.evaluate(LIST_JS)
    if not listing["columns"]:
        await asyncio.sleep(3)
        listing = await page.evaluate(LIST_JS)
    listing["filters"] = await read_menu(
        page, "button.add-filter-button", 'a[data-action="addFilter"]'
    )
    listing["presets"] = await read_menu(page, "button.filters-button", "a[data-action]")
    return listing


async def read_record(page: Page, href: str) -> dict[str, Any]:
    await open_route(page, href, "#main .detail-button-container")
    record: dict[str, Any] = await page.evaluate(RECORD_JS)
    record["menu"] = await read_menu(
        page, "#main .detail-button-container .dropdown-toggle", "a[data-action]"
    )
    return record


async def crawl_entity(page: Page, entity: dict[str, str]) -> dict[str, Any]:
    route = entity["route"]
    result: dict[str, Any] = {"route": route, "label": entity["label"]}
    listing = await read_list(page, route)
    fields = await read_form(page, route)
    if not fields:
        await asyncio.sleep(3)
        fields = await read_form(page, route)
    result["columns"] = listing["columns"]
    result["actions"] = listing["actions"]
    result["filters"] = listing["filters"]
    result["presets"] = listing["presets"]
    result["create"] = {"route": route + "/create", "fields": fields} if fields else None
    result["record"] = None
    if listing["record"]:
        await open_route(page, route, ".list-container thead th")
        result["record"] = await read_record(page, listing["record"])
    return result


async def run(url: str, out: Path, limit: int) -> int:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        try:
            context = await browser.new_context(
                viewport={"width": 1280, "height": 720},
                accept_downloads=False,
                service_workers="block",
                locale="en-US",
            )
            page = await context.new_page()
            await login(page, url)
            links = await page.evaluate(NAV_JS)
            nav = [{"label": x["label"], "route": x["route"]} for x in links]
            print(f"{len(nav)} links found, {len(pick_entities(links, limit))} entities to visit")
            entities: list[dict[str, Any]] = []
            for entity in pick_entities(links, limit):
                try:
                    record = await crawl_entity(page, entity)
                except PlaywrightError as exc:
                    print(f"{entity['route']:<16} failed: {str(exc).splitlines()[0]}")
                    continue
                fields = len(record["create"]["fields"]) if record["create"] else 0
                print(
                    f"{record['route']:<16} columns={len(record['columns']):<3} fields={fields:<3} "
                    f"filters={len(record['filters']):<3} record={'yes' if record['record'] else 'no'}"
                )
                if not record["columns"] or not fields:
                    print(f"{record['route']:<16} warning: partial read, check before using")
                entities.append(record)
        finally:
            await browser.close()
    found = [e for e in entities if e["columns"] or e["create"]]
    if not found:
        print("nothing was learned, the map was not written")
        return 1
    result = {
        "source": url,
        "crawled_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        "nav": nav,
        "entities": found,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(found)} entities written to {out}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Crawl the CRM and write the interface map.")
    parser.add_argument("--url", default="https://demo.us.espocrm.com/")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args.url, args.out, args.limit)))


if __name__ == "__main__":
    main()
