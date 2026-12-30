"""Opt-in Chromium tests with all HTTP requests intercepted by FastAPI's TestClient."""

import shutil
from collections.abc import Iterator
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import Browser, Page, Route, expect, sync_playwright

from app.clients.blizzard import CommodityAuctionsResponse
from app.main import create_app
from tests.test_route_api import blizzard as blizzard

ORIGIN = "http://planner.test"


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as driver:
        instance = driver.chromium.launch(executable_path=shutil.which("chromium"))
        yield instance
        instance.close()


@pytest.fixture
def page(browser: Browser, blizzard: AsyncMock) -> Iterator[Page]:
    errors = []
    with TestClient(create_app(blizzard_client=blizzard)) as client:

        def handle(route: Route) -> None:
            req = route.request
            if not req.url.startswith(ORIGIN + "/"):
                errors.append("Unexpected third-party request")
                route.abort()
                return
            response = client.request(
                req.method,
                req.url.removeprefix(ORIGIN),
                content=req.post_data_buffer,
                headers={"content-type": "application/json"} if req.method == "POST" else {},
            )
            route.fulfill(
                status=response.status_code, headers=dict(response.headers), body=response.content
            )

        tab = browser.new_page(service_workers="block")
        tab.on("pageerror", lambda error: errors.append(str(error)))
        tab.route("**/*", handle)
        yield tab
        tab.close()
    assert not errors


def test_book_and_shared_supply(page: Page) -> None:
    page.goto(ORIGIN)
    expect(page.locator("#quote .total")).to_contain_text("1 silver")
    page.click("#favourite")
    page.click("#stars")
    expect(page.locator(".recipe")).to_have_count(1)
    page.click("#stars")
    page.click("#add")
    page.fill("#search", "TION 11")
    page.click(".recipe")
    page.click("#add")
    page.click("nav a[href='#shopping']")
    total = page.locator("#basket-quote .total")
    expect(total).to_contain_text("3 silver")
    expect(page.locator("#basket-quote details")).to_have_count(1)
    page.click("#basket-quote summary")
    expect(page.locator(".breakdown .row:visible")).to_have_count(3)
    page.locator("#cart input").first.fill("0")
    expect(total).to_have_count(0)
    page.locator("#cart input").first.fill("2")
    expect(total).to_contain_text("Available subtotal")
    expect(page.locator("#basket-quote")).to_contain_text("Missing 1 of 3")
    page.locator("[data-remove]").first.click()
    expect(total).to_contain_text("1 silver")
    page.click("[data-remove]")
    expect(page.locator("#basket-quote")).to_contain_text("Your list is empty")


def test_no_reagents_and_recovery(page: Page) -> None:
    page.goto(ORIGIN)
    page.locator(".recipe").last.click()
    expect(page.locator("#quote")).to_contain_text("Cost unknown")
    expect(page.locator("#quote .total")).to_have_count(0)
    page.locator(".recipe").first.click()
    expect(page.locator("#quote .total")).to_be_visible()
    page.route("**/cost?*", lambda route: route.fulfill(status=504), times=1)
    page.click("#refresh")
    expect(page.locator("#quote [role=alert]")).to_be_visible()
    page.click("#quote button")
    expect(page.locator("#quote .total")).to_be_visible()


def test_conditional_route_and_edit_invalidation(page: Page) -> None:
    page.goto(ORIGIN + "/#levelling")
    page.fill("[name=target_skill]", "3")
    page.click("button[type=submit]")
    expect(page.locator("#route")).to_contain_text("Add a skill rule")
    page.click("#add-rule")
    page.select_option(".rule select", index=1)
    for field, value in zip(page.locator(".rule input").all(), ("1", "2", "1"), strict=True):
        expect(field).to_have_value("")
        field.fill(value)
    page.click("button[type=submit]")
    expect(page.locator("#route .badge")).to_contain_text("Conditional")
    expect(page.locator("#route li")).to_have_count(2)
    expect(page.locator("#route .total")).to_contain_text("3 silver")
    page.locator(".rule input").nth(1).fill("1")
    expect(page.locator("#route .total")).to_have_count(0)
    page.click("button[type=submit]")
    expect(page.locator("#route")).to_contain_text("No sequence")
    expect(page.locator("#route .badge")).to_contain_text("Conditional")


def test_price_precision_and_untrusted_names(page: Page, blizzard: AsyncMock) -> None:
    unsafe = '<img src=x onerror="window.injected=true">'
    tier = blizzard.get_profession_skill_tier.return_value
    tier["categories"][0]["recipes"][0]["name"] = unsafe
    blizzard.get_commodity_auctions.return_value = CommodityAuctionsResponse(
        auctions=[{"item": {"id": 20}, "quantity": 1, "unit_price": 10**17 + 13}]
    )
    page.goto(ORIGIN)
    expect(page.locator("#selection")).to_contain_text(unsafe)
    expect(page.locator("#selection img")).to_have_count(0)
    expect(page.locator("#quote .total")).to_contain_text("13 copper")


def test_mobile_layout_and_stepper(page: Page) -> None:
    page.goto(ORIGIN)
    page.click("#selection [data-step='1']")
    expect(page.locator("#quote .total")).to_contain_text("3 silver")
    for width in (320, 390, 768, 820, 1440):
        page.set_viewport_size({"width": width, "height": 800})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert page.locator("#quote summary").evaluate("el => el.scrollWidth <= el.clientWidth")


def test_switching_recipe_discards_a_pending_quote(page: Page) -> None:
    held = []
    page.route("**/cost?crafts=2", lambda route: held.append(route))
    page.goto(ORIGIN)
    expect(page.locator("#quote .total")).to_be_visible()
    with page.expect_request("**/cost?crafts=2"):
        page.locator("#selection input").fill("2")
    page.locator(".recipe").last.click()
    expect(page.locator("#quote")).to_contain_text("Cost unknown")
    assert len(held) == 1
    held[0].fulfill(status=504)
    expect(page.locator("#quote")).to_contain_text("Cost unknown")
    expect(page.locator("#quote [role=alert]")).to_have_count(0)


def export_code(page: Page, panel: str) -> str:
    page.locator(f"{panel} .export").click()
    code = page.locator("#export textarea").input_value()
    page.click('button[aria-label="Close export"]')
    return code


def test_export_recipe_and_combined_list(page: Page) -> None:
    page.goto(ORIGIN)
    single = export_code(page, "#quote")
    assert single.startswith("CL1,eu,")
    assert single.endswith(",L,full,100;M,20,1,1,100,Herb;C,1,1,Potion%2010;END")
    page.click("#add")
    page.locator(".recipe").nth(1).click()
    page.click("#add")
    page.click("nav a[href='#shopping']")
    combined = export_code(page, "#basket-quote")
    assert combined.endswith(
        ",L,full,300;M,20,2,2,300,Herb;C,1,1,Potion%2010;C,1,1,Potion%2011;END"
    )
    page.locator("#cart input").first.fill("3")
    expect(page.locator("#basket-quote")).to_contain_text("Missing 2 of 4")
    assert ",L,partial,300;M,20,4,2,300,Herb;" in export_code(page, "#basket-quote")
    page.locator("#cart input").first.fill("0")
    expect(page.locator("#basket-quote .export")).to_have_count(0)


def test_export_only_complete_conditional_route(page: Page) -> None:
    page.goto(ORIGIN + "/#levelling")
    page.fill("[name=target_skill]", "3")
    page.click("#add-rule")
    page.select_option(".rule select", index=1)
    for field, value in zip(page.locator(".rule input").all(), ("1", "2", "1"), strict=True):
        field.fill(value)
    page.click("button[type=submit]")
    assert export_code(page, "#route").endswith(
        ",R,full,300;M,20,2,2,300,Herb;S,1,2,100,Potion%2010;S,2,3,200,Potion%2010;END"
    )
    page.locator(".rule input").nth(1).fill("1")
    expect(page.locator("#route .export")).to_have_count(0)
    page.click("button[type=submit]")
    expect(page.locator("#route")).to_contain_text("No sequence")
    expect(page.locator("#route .export")).to_have_count(0)
