#!/usr/bin/env python3
"""Smoke-test a *real* production site (not the Lumen test fixture) in Chromium or WebKit."""
import argparse
import os
import re

from playwright.sync_api import sync_playwright

HOST = os.environ.get("CLIENT_SITE_URL", "http://127.0.0.1:4176")


def must_equal(locator, expected, label):
    actual = (locator.first.text_content() or "").strip()
    assert actual == expected, f"{label}: {actual!r} instead of {expected!r}"


def check(browser, width, height, mobile, language):
    context = browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=mobile,
        has_touch=mobile,
        locale="ru-RU",
        reduced_motion="reduce",
    )
    # External map widgets execute third-party scripts and are not part of
    # the client JS contract. Stub only the map iframe document in this test.
    context.route("https://yandex.ru/map-widget/**", lambda route: route.fulfill(status=200, content_type="text/html", body="<html></html>"))
    page = context.new_page()
    errors = []
    failed_assets = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("response", lambda response: failed_assets.append(response.url)
            if response.status >= 400 and response.url.startswith(HOST)
            and re.search(r"\.(?:js|css|webp|png|jpe?g|svg)(?:\?|$)", response.url)
            else None)
    page.goto(HOST, wait_until="domcontentloaded", timeout=30000)
    data = page.evaluate("window.TANEM_SITE_DATA")
    assert data and data["mode"] == "production", "Site did not load production data"
    if language not in data.get("locales", []):
        device = "touch" if mobile else "desktop"
        print(f"SKIP {width}x{height}, {device}, {language}: locale is not enabled for this client")
        context.close()
        return
    desktop = (width >= 1024) or not mobile
    root = "#salon-desktop-v1" if desktop else "#salon-mobile"
    page.locator(root).wait_for(state="visible", timeout=18000)
    page.wait_for_function("!document.documentElement.classList.contains('br-booting')")
    switch = f'[data-desktop-lang="{language}"]' if desktop else f'[data-lang="{language}"]'
    page.locator(switch).first.click(timeout=9000)
    page.wait_for_timeout(250)
    brand = ".std-header-brand-main" if desktop else ".tn22-title"
    must_equal(page.locator(brand), data["salon"]["name"][language], "brand")
    rating_selector = "#salonDesktopAbout .dct-about-rating" if desktop else "#tn38About .tn42-rating"
    rating_data = data.get("rating") or {}
    expected_rating_count = str(int(rating_data.get("count") or 0))
    expected_rating_value = rating_data.get("value")
    expected_score = f"{float(expected_rating_value):.1f}" if expected_rating_value is not None else "—"
    page.wait_for_function(
        "(args)=>{const n=document.querySelector(args.selector),score=n?.querySelector('strong'),r=score?.getBoundingClientRect();return !!n&&!!score&&/[0-9]/.test(score.textContent.trim())&&n.textContent.includes(args.count)&&!!r&&r.width>0&&r.height>0}",
        arg={"selector":rating_selector,"count":expected_rating_count}, timeout=5000
    )
    rating = page.locator(rating_selector)
    rating_star = rating.locator(".dct-about-rating-star" if desktop else ".tn42-rating-star")
    score_text = re.sub(r"\s+", "", rating.locator("strong").text_content() or "").replace(",", ".")
    score_geometry = rating.locator("strong").evaluate("(e)=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return {display:s.display,visibility:s.visibility,opacity:parseFloat(s.opacity),width:r.width,height:r.height}}")
    assert score_text == expected_score.replace(",", "."), (language, score_text, expected_score)
    assert score_geometry["display"] != "none" and score_geometry["visibility"] != "hidden" and score_geometry["opacity"] > 0 and score_geometry["width"] > 0 and score_geometry["height"] > 0, score_geometry
    assert expected_rating_count in rating.locator("span:last-child").text_content()
    assert rating_star.evaluate("(e)=>getComputedStyle(e).color") == "rgb(228, 173, 53)"
    if not desktop:
        hero = page.locator("#tn13Top")
        hero_box = hero.bounding_box()
        title_box = page.locator("#tn13Top .tn22-title").bounding_box()
        work_box = page.locator("#tn13Top .tn22-worklink").bounding_box()
        portfolio_section = page.locator("#tn13Portfolio")
        portfolio_box = portfolio_section.bounding_box() if data["media"]["portfolio"] else None
        assert abs(hero_box["height"]-height) <= 2, (width,height,hero_box)
        if data["media"]["portfolio"]:
            assert portfolio_box is not None and portfolio_box["y"] >= height-2, (width,height,portfolio_box)
        else:
            assert portfolio_box is None and portfolio_section.is_hidden(), (width,height,portfolio_box)
        assert work_box["y"]+work_box["height"] <= hero_box["height"]-7, (width,height,work_box,hero_box)
        assert abs((title_box["x"]+title_box["width"]/2)-(hero_box["x"]+hero_box["width"]/2)) <= 2, (width,height,title_box,hero_box)
        nav_style = page.locator(".tn23-section-nav").evaluate("(e)=>({position:getComputedStyle(e).position,top:getComputedStyle(e).top,overflowY:getComputedStyle(e).overflowY,touchAction:getComputedStyle(e).touchAction})")
        assert nav_style == {"position":"fixed","top":"0px","overflowY":"hidden","touchAction":"pan-x"}, nav_style
        card_shadow = page.locator("#tn13Top .tn22-card").evaluate("(e)=>getComputedStyle(e).boxShadow")
        assert card_shadow != "none" and "rgba(" in card_shadow, card_shadow
        page.locator("#tn13Top .tn22-menu").click()
        nav_box = page.locator("#salon-mobile .tn22-navpop.open").bounding_box()
        assert nav_box["x"] <= 1 and nav_box["width"] >= width-2, (width,height,nav_box)
        page.locator("#tn13Top .tn22-menu").click()
        page.wait_for_timeout(80)
        overflow = page.evaluate("({document:document.documentElement.scrollWidth,viewport:window.innerWidth})")
        assert overflow["document"] <= overflow["viewport"]+1, (width,height,overflow)
    if desktop:
        assert page.locator(".std-header-brand-main img").count() == 0, "Desktop header must always use one-line text branding"
    if desktop and data.get("media", {}).get("hero"):
        hero = data["media"]["hero"][0]
        expected_hero = hero if isinstance(hero, str) else hero.get("src")
        assert page.locator("#stdHeroMedia").first.get_attribute("src") == expected_hero, "Desktop hero did not use canonical hero"
    assert data["salon"]["name"][language] in page.title(), "Incorrect page title"
    cards = page.locator("#stdServiceList .dct-service-card" if desktop
                         else "#tn13Services .tn31-service-row")
    assert 0 < cards.count() <= len(data["services"]), "Wrong number of service cards"
    if desktop:
        category_tabs = page.locator("#stdServiceTabs [data-service-category]")
        category_labels = category_tabs.evaluate_all("(els)=>els.map(e=>e.dataset.serviceCategory)")
        real_categories = [cat for cat in data["categoryOrder"] if any(service["category"] == cat for service in data["services"])]
        if len(data["services"]) > 25:
            assert "Все" not in category_labels and category_labels[0] == real_categories[0], category_labels
            assert category_tabs.first.get_attribute("aria-selected") == "true"
        else:
            assert category_labels[0] == "Все", category_labels
    team_section = page.locator("#salonDesktopTeam" if desktop else "#tn13Team")
    reviews_section = page.locator("#salonDesktopReviews" if desktop else "#tn13Reviews")
    assert not team_section.is_hidden(), "Team is a permanent structural section"
    assert not reviews_section.is_hidden(), "Reviews are a permanent structural section"
    if not data["team"]:
        placeholder_cards = page.locator("#salonDesktopTeam .std-master.is-placeholder" if desktop else "#tn13Team .tn22-master-card.is-placeholder")
        assert placeholder_cards.count() == 4, "Empty team must preserve four neutral visual master cards"
        real_team_cards = page.locator("#salonDesktopTeam [data-desktop-master]" if desktop else "#tn13Team [data-mid]")
        assert real_team_cards.count() == 0, "Neutral team cards must not become invented specialists"
    if not data["reviews"]:
        review_cards = page.locator("#salonDesktopReviews .std-review-card" if desktop else "#tn13Reviews .br-review-card")
        assert review_cards.count() == 0, "Empty reviews state must not invent reviews"
    if not data["media"]["portfolio"]:
        portfolio_section = page.locator("#salonDesktopPortfolio" if desktop else "#tn13Portfolio")
        assert portfolio_section.is_hidden(), "Empty portfolio should remain optional"
    messenger_card = page.locator('#salonDesktopContacts [data-contact-type="messenger"]' if desktop else '#tn13Visit [data-contact-type="messenger"]')
    if not data.get("contacts", {}).get("messengerUrl"):
        assert messenger_card.count() == 1 and messenger_card.is_hidden(), "Missing messenger must not leave a visible contact card"
    address_sub = page.locator('#salonDesktopContacts [data-contact-type="address"] .std-contact-card-sub' if desktop else '#tn13Visit [data-contact-type="address"] strong+span')
    expected_map_copy = ("Открыть в Яндекс Картах" if data.get("country") == "RU" else "Открыть в Google Maps") if language == "ru" else ("Open in Yandex Maps" if data.get("country") == "RU" else "Open in Google Maps")
    if language in ("ru", "en"):
        must_equal(address_sub, expected_map_copy, "map provider action")
    map_frame = page.locator("#salonDesktopContacts .std-contact-map iframe" if desktop else "#tn13Visit .tn22-mapwrap iframe")
    expected_embed = data.get("contacts", {}).get("mapEmbedUrl")
    if expected_embed:
        assert map_frame.get_attribute("src") == expected_embed, "Yandex map iframe did not receive the configured embed URL"
        map_geometry = map_frame.evaluate("(e)=>{const r=e.getBoundingClientRect(),p=e.parentElement.getBoundingClientRect();return {width:r.width,height:r.height,parentWidth:p.width,parentHeight:p.height,display:getComputedStyle(e).display}}")
        minimum_map_height = 250 if desktop else 150
        assert map_geometry["width"]>250 and map_geometry["height"]>minimum_map_height and map_geometry["display"]!="none", f"Map iframe is not visibly sized: {map_geometry}"


    # Owner-requested Beauty Lab checks, separate from the generic production smoke.
    directions = [m for m in data["team"] if m.get("profileType") == "direction"]
    if directions:
        assert len(directions) == len(data["categoryOrder"])
        assert directions[0]["categories"] == [data["categoryOrder"][0]]
        assert page.locator(".tanem-service-description").count() == 0
        if desktop:
            assert page.locator(".std-nav a").evaluate_all("(els)=>els.map(e=>e.hash)")[2:5] == ["#salonDesktopAbout", "#salonDesktopTeam", "#salonDesktopReviews"]
        air = page.locator('[data-tanem-service-id="service-001"]').first
        dry = page.locator('[data-tanem-service-id="service-003"]').first
        assert re.sub(r"\s+", "", air.locator(".tanem-service-price").inner_text()) == ("от17000₽" if language == "ru" else "from17000₽")
        assert re.sub(r"\s+", "", dry.locator(".tanem-service-price").inner_text()) == "1500₽"
        position = "(e)=>{const r=e.getBoundingClientRect(),p=e.querySelector('.tanem-service-price').getBoundingClientRect();return [p.top-r.top,p.right-r.left]}"
        before = air.evaluate(position)
        side_alignment = air.evaluate("(e)=>{const c=e.querySelector('.tanem-service-copy').getBoundingClientRect(),s=e.querySelector('.tanem-service-side').getBoundingClientRect();return {delta:(s.top+s.height/2)-(c.top+c.height/2),copy:c.height,side:s.height}}")
        assert abs(side_alignment["delta"]) <= 2, side_alignment
        title_button = air.evaluate("(e)=>{const t=e.querySelector('.tanem-service-title').getBoundingClientRect(),s=e.querySelector('.tanem-options-label').getBoundingClientRect();return {left:Math.abs(s.left-t.left),gap:s.top-t.bottom}}")
        assert title_button["left"] <= 2 and -2 <= title_button["gap"] <= 14, title_button
        assert air.locator("summary").evaluate("(e)=>getComputedStyle(e).borderTopStyle==='none'&&getComputedStyle(e).backgroundColor==='rgba(0, 0, 0, 0)'")
        label_style = air.locator(".tanem-options-label").evaluate("(e)=>{const s=getComputedStyle(e),p=getComputedStyle(e,'::after');return {underline:parseFloat(s.borderBottomWidth),underlineStyle:s.borderBottomStyle,arrow:p.content,arrowTransform:p.transform,color:s.color}}")
        assert label_style["underline"]>=1 and "→" in label_style["arrow"], label_style
        closed_arrow = air.locator(".tanem-options-label").evaluate("(e)=>getComputedStyle(e,'::after').transform")
        air.locator("summary").click()
        assert air.locator("details").get_attribute("open") is not None
        page.wait_for_function("(()=>{const e=document.querySelector('[data-tanem-service-id=service-001] .tanem-options-label');if(!e)return false;const m=new DOMMatrixReadOnly(getComputedStyle(e,'::after').transform);return Math.abs(m.a)<.02&&m.b>.98&&m.c<-.98&&Math.abs(m.d)<.02})()", timeout=1200)
        open_arrow = air.locator(".tanem-options-label").evaluate("(e)=>{const m=new DOMMatrixReadOnly(getComputedStyle(e,'::after').transform);return {a:m.a,b:m.b,c:m.c,d:m.d,expanded:e.closest('.tanem-service-options').dataset.expanded,rotation:e.style.getPropertyValue('--tanem-arrow-rotation')}}")
        assert open_arrow["expanded"] == "true" and open_arrow["rotation"] == "90deg" and abs(open_arrow["a"]) < .02 and open_arrow["b"] > .98 and open_arrow["c"] < -.98 and abs(open_arrow["d"]) < .02, (closed_arrow,open_arrow)
        rows = air.locator(".tanem-service-tariffs > div")
        assert rows.count() == 4
        bounds = rows.evaluate_all("(els)=>els.map(e=>{const a=e.querySelector('dt'),b=e.querySelector('dd');return {h:a.getBoundingClientRect().height,line:parseFloat(getComputedStyle(a).lineHeight),labelRight:a.getBoundingClientRect().right,priceLeft:b.getBoundingClientRect().left,priceRight:b.getBoundingClientRect().right}})")
        assert all(r["labelRight"] <= r["priceLeft"] + 1 for r in bounds), bounds
        assert all(r["h"] <= r["line"] + 1 for r in bounds[:3]), bounds
        assert max(r["priceLeft"] for r in bounds) - min(r["priceLeft"] for r in bounds) <= 1, bounds
        main_price_left = air.locator(".tanem-service-price").evaluate("(e)=>e.getBoundingClientRect().left")
        assert max(r["priceRight"] for r in bounds) <= air.bounding_box()["x"] + air.bounding_box()["width"] - 10, bounds
        assert air.locator(".tanem-options-label").evaluate("(e)=>getComputedStyle(e,'::after').transform!=='none'")
        after = air.evaluate(position)
        assert max(abs(a-b) for a,b in zip(before,after)) <= 1, (before,after)
        air.locator("summary").click()
        if not desktop:
            air.scroll_into_view_if_needed()
            page.wait_for_function("document.querySelector('.tn23-section-nav').classList.contains('visible')")
            air.locator(".tanem-service-book").click()
            page.locator("#tn13BookSheet.open").wait_for(state="visible")
            assert page.locator(".tn23-section-nav").evaluate("(e)=>e.classList.contains('visible')")
            page.locator("#tn13BookClose").click()
            page.wait_for_function("!document.querySelector('#tn13BookSheet').classList.contains('closing')")
        page.locator("#stdOpenGallery" if desktop else ".tn22-port-all").click()
        tabs = page.locator("#stdGalleryBrowserTabs [data-gallery-category]" if desktop else "#tn13Gallery [data-gcat]")
        tabs.first.wait_for(state="visible")
        attr = "data-gallery-category" if desktop else "data-gcat"
        assert tabs.nth(0).get_attribute(attr) == "Салон"
        assert tabs.nth(1).get_attribute(attr) == "Волосы"
        assert "active" in (tabs.nth(1).get_attribute("class") or "")
        page.locator("#stdGalleryBrowserBack" if desktop else ".tn22-gallery-back").click()
        if not desktop:
            page.wait_for_function("!document.querySelector('#tn13Gallery').classList.contains('closing')")
        # Validate the data model itself: every catalogue service belongs to exactly one
        # direction, and every direction's portfolio photos come only from its category.
        assert len(directions) == len(data["categoryOrder"])
        assigned_service_ids = []
        gallery_category_by_src = {}
        for category, photos in data["media"]["gallery"].items():
            for photo in photos:
                gallery_category_by_src[photo["src"]] = category
        for index, direction in enumerate(directions):
            assert direction["categories"] == [data["categoryOrder"][index]], direction
            expected_ids = [service["id"] for service in data["services"] if service["category"] in direction["categories"]]
            assert direction["serviceIds"] == expected_ids, (direction["id"], direction["serviceIds"], expected_ids)
            assigned_service_ids.extend(direction["serviceIds"])
            assert all(gallery_category_by_src.get(src) == direction["categories"][0] for src in direction["work"]), direction["id"]
            assert direction["about"]["ru"] == "Профиль специалиста пока не заполнен.", direction["id"]
        assert len(assigned_service_ids) == len(set(assigned_service_ids)) == len(data["services"])
        assert set(assigned_service_ids) == {service["id"] for service in data["services"]}
        assert not any("супердлинные при расходе 60" in str(service).lower() for service in data["services"])

        avatars = page.locator(".std-master-avatar" if desktop else ".tn22-master-circle").evaluate_all("(els)=>els.filter(e=>e.getClientRects().length&&e.closest('button')).map(e=>e.getBoundingClientRect().top)")
        team_cards = page.locator("#salonDesktopTeam [data-desktop-master]" if desktop else "#tn13Team [data-mid]")
        assert team_cards.count() == len(directions)
        if desktop:
            # Desktop team cards are intentionally paged four at a time in a 2x2 grid.
            assert len(avatars) == min(4,len(directions)), avatars
            rows = []
            for y in sorted(avatars):
                if not rows or abs(y-rows[-1][0]) > 1:
                    rows.append([y])
                else:
                    rows[-1].append(y)
            assert len(rows) == 2 and all(len(row)==2 and max(row)-min(row)<=1 for row in rows), avatars
        else:
            # Mobile team is a single horizontal strip; long role text must not push avatars down.
            assert len(avatars) == len(directions) and max(avatars)-min(avatars) <= 1, avatars

        # Exhaustively open all direction profiles on the canonical desktop and phone
        # sizes. Desktop uses its visible four-card pages; other viewports exercise the first profile.
        profile_directions = directions if language == "ru" and (width,height) in ((1366,900),(390,844)) else directions[:1]
        for profile_index,direction in enumerate(profile_directions):
            if desktop and profile_index == 4:
                next_page = page.locator("#salonDesktopTeam .tanem-team-controls [data-turn='1']")
                assert next_page.count() == 1
                next_page.click()
                page.wait_for_function("document.querySelectorAll('#salonDesktopTeam .std-master[hidden]').length===4", timeout=5000)
            master = page.locator(f'[data-desktop-master="{direction["id"]}"]' if desktop else f'[data-mid="{direction["id"]}"]').first
            master.wait_for(state="visible", timeout=10000)
            master.click()
            overlay = page.locator("#stdMasterOverlay" if desktop else ".tn22-master-page")
            overlay.locator(".tanem-master-head").wait_for(state="visible")
            assert overlay.locator(".tanem-master-head h2").inner_text() == direction["name"][language]
            assert overlay.locator(".tanem-master-head p").inner_text() == direction["role"][language]
            assert overlay.locator(".tanem-master-bio").inner_text() == direction["about"][language]
            service_section = overlay.locator("#tanem-master-services")
            initial_ids = service_section.locator("[data-tanem-service-id]").evaluate_all("(els)=>els.map(e=>e.dataset.tanemServiceId)")
            assert initial_ids == direction["serviceIds"][:6], (direction["id"],initial_ids,direction["serviceIds"][:6])
            assert overlay.locator(".tanem-service-description").count() == 0
            expand_all = service_section.locator("[data-master-expand]")
            if len(direction["serviceIds"]) > 6:
                assert expand_all.count() == 1, direction["id"]
                expand_all.click()
                page.wait_for_function("(count)=>document.querySelectorAll('#tanem-master-services [data-tanem-service-id]').length===count", arg=len(direction["serviceIds"]), timeout=5000)
                full_ids = service_section.locator("[data-tanem-service-id]").evaluate_all("(els)=>els.map(e=>e.dataset.tanemServiceId)")
                assert full_ids == direction["serviceIds"], (direction["id"],full_ids,direction["serviceIds"])
            else:
                assert expand_all.count() == 0, direction["id"]
                assert initial_ids == direction["serviceIds"], direction["id"]

            works = overlay.locator(".tanem-master-gallery img").evaluate_all("(els)=>els.map(e=>e.getAttribute('src'))")
            expected_visible_works = direction["work"][:(6 if desktop else 4)]
            assert works == expected_visible_works, (direction["id"],works,expected_visible_works)
            gallery_button = overlay.locator("#tanem-master-portfolio [data-master-gallery]")
            if direction["work"]:
                assert gallery_button.count() == 1, direction["id"]
                gallery_button.click()
                if desktop:
                    gallery_tabs = page.locator("#stdGalleryBrowserTabs [data-gallery-category]")
                    gallery_tabs.first.wait_for(state="visible")
                    active_category = gallery_tabs.evaluate_all("(els)=>els.find(e=>e.classList.contains('active'))?.dataset.galleryCategory")
                    assert active_category == direction["categories"][0], (direction["id"],active_category)
                    page.locator("#stdGalleryBrowserBack").click()
                    page.wait_for_function("!document.querySelector('#stdGalleryBrowser').classList.contains('open')")
                else:
                    gallery_tabs = page.locator("#tn13Gallery [data-gcat]")
                    gallery_tabs.first.wait_for(state="visible")
                    active_category = gallery_tabs.evaluate_all("(els)=>els.find(e=>e.classList.contains('active'))?.dataset.gcat")
                    assert active_category == direction["categories"][0], (direction["id"],active_category)
                    page.locator("#tn13Gallery .tn22-gallery-back").click()
                    page.wait_for_function("!document.querySelector('#tn13Gallery').classList.contains('closing')")
            else:
                assert gallery_button.count() == 0, direction["id"]
                assert "Фотографии пока не добавлены" in overlay.locator("#tanem-master-portfolio .tanem-master-empty").inner_text()

            master_options=overlay.locator(".tanem-master-price-list .tanem-service-options")
            if master_options.count():
                master_link_style = master_options.first.locator(".tanem-options-label").evaluate("(e)=>({underline:parseFloat(getComputedStyle(e).borderBottomWidth),color:getComputedStyle(e).color,arrow:getComputedStyle(e,'::after').content})")
                assert master_link_style["underline"] >= 1 and master_link_style["color"] == "rgb(101, 91, 82)" and "→" in master_link_style["arrow"], (direction["id"],master_link_style)
            if direction["id"] == "direction-1":
                master_air = overlay.locator('[data-tanem-service-id="service-001"]')
                assert re.sub(r"\s+","",master_air.locator(".tanem-service-price").inner_text()) == ("от17000₽" if language=="ru" else "from17000₽")
            overlay.locator("#stdMasterPageClose" if desktop else ".tn22-back").click()
            if desktop:
                page.wait_for_function("!document.querySelector('#stdMasterOverlay').classList.contains('open')")
            else:
                page.wait_for_function("!document.querySelector('.tn22-master-page').classList.contains('closing')")

        if not desktop:
            page.locator("#tn13Reviews").scroll_into_view_if_needed()
            page.wait_for_function("document.querySelector('.tn23-section-nav').classList.contains('visible')")
            page.locator('.tn23-section-nav [data-section="tn13Reviews"]').click()
            page.wait_for_function("document.querySelector('.tn23-section-nav button[data-section=tn13Reviews]').classList.contains('active')")
            page.locator('.tn23-section-nav [data-section="tn13Visit"]').click()
            page.wait_for_function("(()=>{const nav=document.querySelector('.tn23-section-nav'),btn=nav?.querySelector('button[data-section=tn13Visit]'),section=document.querySelector('#tn13Visit'),r=section?.getBoundingClientRect();return !!btn?.classList.contains('active')&&!!r&&r.bottom>nav.getBoundingClientRect().bottom&&r.top<window.innerHeight})()", timeout=6000)

    sample = page.locator("#stdHeaderBookBtn" if desktop else ".tn22-cta")
    sample.click(timeout=9000)
    links = page.locator("#stdBookOverlay .std-book-options a" if desktop
                         else "#tn13BookSheet .tn50-book-option")
    assert links.count() > 0, "Booking actions are missing"
    for href in [link.get_attribute("href") for link in links.all()]:
        assert href and href != "#" and (
            href.startswith(("https://", "tel:", "tg:", "viber:", "whatsapp:"))
        ), f"Invalid booking destination: {href}"
    visible = page.locator("body").inner_text()
    assert not re.search(r"SALON NAME|(?:Услуга|Service)\s+\d{2}\b", visible), (
        "Demo labels remain visible on a production page")
    # Google Maps embed can emit WebKit-only internal errors from its third-party
    # frame. Keep the filter narrow so TANEM application errors still fail the run.
    google_maps_frame_noise = (
        'Could not load "search_impl".',
        'Could not load "util".',
        'maps.googleapis.com/maps/api/mapsjs/gen_204?csp_test=true due to access control checks.',
    )
    app_errors = [error for error in errors if not any(token in error for token in google_maps_frame_noise)]
    assert not app_errors, f"JavaScript errors: {app_errors}"
    assert not failed_assets, f"Missing site assets: {failed_assets}"
    context.close()
    print(f"PASS {width}x{height}, {'touch' if mobile else 'desktop'}, {language}: customer data, cards and booking")


def check_motion(browser):
    context = browser.new_context(
        viewport={"width":390,"height":844},
        is_mobile=True,
        has_touch=True,
        locale="ru-RU",
        reduced_motion="no-preference",
    )
    context.route("https://yandex.ru/map-widget/**", lambda route: route.fulfill(status=200, content_type="text/html", body="<html></html>"))
    context.route(
        "https://www.google.com/maps?*",
        lambda route: route.fulfill(status=200, content_type="text/html", body="<html></html>"),
    )
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(HOST, wait_until="domcontentloaded", timeout=30000)
    page.locator("#salon-mobile").wait_for(state="visible", timeout=18000)
    page.wait_for_function("!document.documentElement.classList.contains('br-booting')")

    hint = page.locator(".tn22-worklink").evaluate("(e)=>({name:getComputedStyle(e).animationName,duration:getComputedStyle(e).animationDuration})")
    assert hint["name"] == "tanem-gallery-hint" and "7s" in hint["duration"], hint

    # Rotate an already open page without reloading the mobile bundle.
    hero = page.locator("#tn13Top")
    work_link = hero.locator(".tn22-worklink")
    page.set_viewport_size({"width": 844, "height": 390})
    page.wait_for_function("Math.abs(document.querySelector('#tn13Top').offsetHeight - innerHeight) <= 2")
    hero_box, work_box = hero.bounding_box(), work_link.bounding_box()
    title_box = hero.locator(".tn22-title").bounding_box()
    assert work_box["y"] + work_box["height"] <= hero_box["y"] + hero_box["height"], work_box
    assert abs(title_box["x"] + title_box["width"] / 2 - (hero_box["x"] + hero_box["width"] / 2)) <= 2, title_box
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_function("Math.abs(document.querySelector('#tn13Top').offsetHeight - innerHeight) <= 2")

    data = page.evaluate("window.TANEM_SITE_DATA")
    # Only the actual client has clickable direction profiles. The fixture has neutral cards.
    direction = next((member for member in data["team"] if member.get("profileType") == "direction"), None)
    if direction:
        # The profile transition is tested with normal motion, then booking is opened
        # from inside that profile to verify nested scroll-lock restoration.
        page.locator("#tn13Team").scroll_into_view_if_needed()
        master_card = page.locator(f'[data-mid="{direction["id"]}"]')
        master_card.wait_for(state="visible", timeout=15000)
        master_card.click()
        page.locator(".tn22-master-page.open").wait_for(state="visible")
        shell = page.locator(".tn22-master-shell")
        master_motion = shell.evaluate("(e)=>({duration:getComputedStyle(e).transitionDuration,property:getComputedStyle(e).transitionProperty,transform:getComputedStyle(e).transform})")
        assert "0.52s" in master_motion["duration"] and "transform" in master_motion["property"], master_motion

        master_service = page.locator('.tn22-master-page .tanem-service-card')
        master_service.locator(".tanem-service-book").first.click()
        panel = page.locator("#tn13BookSheet .tn13-panel")
        page.locator("#tn13BookSheet.open").wait_for(state="visible")
        booking_motion = panel.evaluate("(e)=>({duration:getComputedStyle(e).transitionDuration,property:getComputedStyle(e).transitionProperty,transform:getComputedStyle(e).transform})")
        assert "0.44s" in booking_motion["duration"] and "transform" in booking_motion["property"], booking_motion
        page.locator("#tn13BookClose").click()
        page.wait_for_function("!document.querySelector('#tn13BookSheet').classList.contains('closing')")
        assert page.evaluate("document.body.style.position") == "fixed" and page.evaluate("document.documentElement.style.overflow") == "hidden", "closing a nested booking sheet must keep the still-open master profile locked"

        page.locator(".tn22-back").click()
        page.wait_for_function("!document.querySelector('.tn22-master-page').classList.contains('closing')")
        assert page.evaluate("document.body.style.position") == "" and page.evaluate("document.body.style.overflow") == "" and page.evaluate("document.documentElement.style.overflow") == "", "closing the master profile must restore page scrolling"

    if data["media"]["portfolio"]:
        page.locator(".tn22-port-all").click()
        gallery = page.locator("#tn13Gallery")
        page.locator("#tn13Gallery.open").wait_for(state="visible")
        gallery_motion = gallery.evaluate("(e)=>({duration:getComputedStyle(e).transitionDuration,property:getComputedStyle(e).transitionProperty,transform:getComputedStyle(e).transform})")
        assert "0.6s" in gallery_motion["duration"] and "transform" in gallery_motion["property"], gallery_motion
        page.locator("#tn13Gallery .tn22-gallery-back").click()
        page.wait_for_function("!document.querySelector('#tn13Gallery').classList.contains('closing')")

    tariff_card = page.locator("#tn13Services .tanem-service-card").filter(
        has=page.locator(".tanem-service-options")
    ).first
    if tariff_card.count():
        tariff_card.locator("summary").click()
        panel = tariff_card.locator(".tanem-options-panel")
        assert panel.evaluate("(e)=>e.getAnimations().some(a=>a.effect?.getTiming().duration===260)")
        panel.wait_for(state="visible")

    page.locator("#tn13Reviews").scroll_into_view_if_needed()
    visit_button = page.locator('.tn23-section-nav [data-section="tn13Visit"]')
    visit_button.click()
    page.wait_for_function("""() => {
        const nav = document.querySelector('.tn23-section-nav');
        const visit = document.querySelector('#tn13Visit').getBoundingClientRect();
        return visit.top <= nav.getBoundingClientRect().bottom + 4
            && nav.querySelector('[data-section=tn13Visit]').classList.contains('active');
    }""")
    page.evaluate("window.scrollTo(0, document.scrollingElement.scrollHeight)")
    assert "active" in visit_button.get_attribute("class").split()
    assert not errors, errors
    context.close()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=["chromium", "webkit"], default="chromium")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = getattr(playwright, args.engine).launch(headless=True)
        try:
            for case in [(1366, 900, False, "ru"), (1366, 900, False, "en"),
                         (1366, 900, False, "hy"), (390, 844, True, "ru"),
                         (390, 844, True, "en"), (390, 844, True, "hy"), (430, 932, True, "ru"),
                         (402, 874, True, "ru"), (844, 390, True, "ru"),
                         (932, 430, True, "ru"), (1180, 820, True, "ru")]:
                check(browser, *case)
        finally:
            browser.close()
        motion_browser = getattr(playwright, args.engine).launch(headless=True)
        try:
            check_motion(motion_browser)
        finally:
            motion_browser.close()
    print("PASS actual production site on desktop, phone and touch tablet, including motion")


if __name__ == "__main__":
    main()
