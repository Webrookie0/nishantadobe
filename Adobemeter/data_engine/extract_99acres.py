"""
99acres Dwarka-Delhi property scraper
Uses Playwright network interception to capture the API JSON response
that 99acres loads when the page opens — this contains full lat/lon data.
No API key needed. Saves incrementally to raw_99acres_properties.json.
"""
import asyncio
import json
import random
import re
import pygeohash
from playwright.async_api import async_playwright, Route
from playwright_stealth import Stealth

# ─────────────────────────────────────────────────────────────────────────────
START_URLS = [
    # Dwarka General - Different Sorts
    "https://www.99acres.com/search/property/buy/dwarka-delhi?city=220&locality=1164585&res_com=R&sort_field=price_l_h",
    "https://www.99acres.com/search/property/buy/dwarka-delhi?city=220&locality=1164585&res_com=R&sort_field=price_h_l",
    # Dwarka by BHK segments
    "https://www.99acres.com/search/property/buy/dwarka-delhi?city=220&locality=1164585&bedroom_num=1&res_com=R",
    "https://www.99acres.com/search/property/buy/dwarka-delhi?city=220&locality=1164585&bedroom_num=2&res_com=R",
    "https://www.99acres.com/search/property/buy/dwarka-delhi?city=220&locality=1164585&bedroom_num=3&res_com=R",
    "https://www.99acres.com/search/property/buy/dwarka-delhi?city=220&locality=1164585&bedroom_num=4&res_com=R",
    # Specific Major Sectors
    "https://www.99acres.com/search/property/buy/sector-1-dwarka?city=220&locality=611001&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-2-dwarka?city=220&locality=611002&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-3-dwarka?city=220&locality=611003&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-4-dwarka?city=220&locality=611004&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-5-dwarka?city=220&locality=611005&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-6-dwarka?city=220&locality=611006&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-7-dwarka?city=220&locality=611007&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-8-dwarka?city=220&locality=611008&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-9-dwarka?city=220&locality=611009&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-10-dwarka?city=220&locality=611010&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-11-dwarka?city=220&locality=611011&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-12-dwarka?city=220&locality=611012&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-13-dwarka?city=220&locality=611013&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-14-dwarka?city=220&locality=611014&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-15-dwarka?city=220&locality=611015&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-16-dwarka?city=220&locality=611016&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-17-dwarka?city=220&locality=611017&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-18-dwarka?city=220&locality=611018&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-19-dwarka?city=220&locality=611019&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-20-dwarka?city=220&locality=611020&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-21-dwarka?city=220&locality=611021&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-22-dwarka?city=220&locality=611022&res_com=R",
    "https://www.99acres.com/search/property/buy/sector-23-dwarka?city=220&locality=611023&res_com=R",
]
OUTPUT_FILE = "raw_99acres_properties.json"
MAX_PAGES   = 15
# ─────────────────────────────────────────────────────────────────────────────


async def human_delay(lo=1.5, hi=4.0):
    await asyncio.sleep(random.uniform(lo, hi))


async def human_scroll(page, steps=10):
    for _ in range(steps):
        await page.mouse.wheel(0, random.randint(250, 600))
        await asyncio.sleep(random.uniform(0.3, 0.9))
    await page.mouse.wheel(0, -random.randint(80, 200))


def _dig_props(blob):
    """Recursively find the property listing array inside any JSON blob."""
    if isinstance(blob, list) and blob and isinstance(blob[0], dict):
        if any(k in blob[0] for k in ("SPID", "MAP_DETAILS", "PROP_NAME", "MIN_PRICE", "LATITUDE")):
            return blob
    if isinstance(blob, dict):
        for k, v in blob.items():
            r = _dig_props(v)
            if r:
                return r
    return None


def clean_price(val):
    if val is None: return None
    if isinstance(val, (int, float)): return int(val)
    s = str(val).replace(",", "").replace("₹", "").strip()
    try:
        n = float(re.sub(r"[^\d.]", "", s.split()[0]))
        low = s.lower()
        if "cr" in low:   n *= 10_000_000
        elif "lac" in low or "lakh" in low: n *= 100_000
        return int(n)
    except Exception:
        return None


def process(raw):
    """Map raw 99acres API fields → Adobemeter schema with geohash_id."""
    md  = raw.get("MAP_DETAILS") or {}
    lat = md.get("LATITUDE") or raw.get("LATITUDE") or raw.get("lat")
    lon = md.get("LONGITUDE") or raw.get("LONGITUDE") or raw.get("lon")
    geohash_id = None
    if lat and lon:
        try:
            lat = float(lat); lon = float(lon)
            geohash_id = pygeohash.encode(lat, lon, precision=6)
        except Exception:
            lat = lon = None

    desc    = str(raw.get("DESCRIPTION", "")).lower()
    furn_r  = str(raw.get("FURNISH_LABEL", raw.get("FURNISHED", ""))).lower()
    if "fully furnished" in desc or furn_r == "furnished": furn = "fully_furnished"
    elif "semi" in desc or "semi" in furn_r:               furn = "semi_furnished"
    elif "unfurnished" in desc or furn_r == "unfurnished": furn = "unfurnished"
    else:                                                  furn = None

    amenities = str(raw.get("AMENITIES", raw.get("HIGHLIGHTS", ""))).lower()
    sec_m = re.search(r"sector[\s\-]*(\d+)", str(raw.get("LOCALITY", "")), re.I)

    return {
        "acres99_id":            raw.get("SPID") or raw.get("id"),
        "title":                 raw.get("PROP_NAME") or raw.get("PROP_HEADING"),
        "locality":              raw.get("LOCALITY"),
        "sector":                int(sec_m.group(1)) if sec_m else None,
        "lat":                   lat,
        "lon":                   lon,
        "geohash_id":            geohash_id,
        "sale_price":            clean_price(raw.get("MIN_PRICE") or raw.get("PRICE")),
        "bedrooms":              raw.get("BEDROOM_NUM") or raw.get("bedrooms"),
        "bathrooms":             raw.get("BATHROOM_NUM") or raw.get("bathrooms"),
        "covered_area_sqft":     raw.get("AREA") or raw.get("covered_area"),
        "carpet_area_sqft":      raw.get("CARPET_AREA"),
        "property_type":         raw.get("PROPERTY_TYPE"),
        "furnishing":            furn,
        "has_premium_amenities": any(k in amenities for k in ["pool","gym","club","squash","tennis"]),
        "society":               raw.get("PROJECT_NAME"),
        "status":                raw.get("POSSESSION_STATUS"),
        "url":                   raw.get("PROP_URL"),
    }


async def scrape():
    # Load existing data to resume/deduplicate
    all_cleaned = []
    seen = set()
    try:
        with open(OUTPUT_FILE, "r") as f:
            all_cleaned = json.load(f)
            for p in all_cleaned:
                if p.get("acres99_id"):
                    seen.add(str(p["acres99_id"]))
        print(f"Loaded {len(all_cleaned)} existing properties.")
    except Exception:
        print("Starting fresh dataset.")

    skipped = 0
    page_responses = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=False,
            slow_mo=50,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox", "--start-maximized"]
        )
        context = await browser.new_context(
            viewport={"width": 1366, "height": 768},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
            locale="en-IN", timezone_id="Asia/Kolkata"
        )
        page = await context.new_page()
        await Stealth().apply_stealth_async(page)

        async def on_response(response):
            if any(k in response.url for k in ["api-aggregator/srp", "search/property"]):
                try:
                    if "json" in response.headers.get("content-type", ""):
                        body = await response.json()
                        props = _dig_props(body)
                        if props: page_responses.append(props)
                except Exception: pass

        page.on("response", on_response)

        for base_url in START_URLS:
            print(f"\nTargeting: {base_url[:60]}...")
            for pg in range(1, MAX_PAGES + 1):
                url = base_url + (f"&page={pg}" if pg > 1 else "")
                print(f"  [page {pg}/{MAX_PAGES}]")
                page_responses.clear()

                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=40000)
                    await human_delay(2, 4)
                    await human_scroll(page, steps=10)
                except Exception as e:
                    print(f"    skip page: {e}")
                    continue

                raw_list = []
                for batch in page_responses: raw_list.extend(batch)
                
                # Fallback to JS state
                if not raw_list:
                    for var in ["__INITIAL_STATE__", "__PRELOADED_STATE__"]:
                        try:
                            data = await page.evaluate(f"() => window['{var}'] ? JSON.stringify(window['{var}']) : null")
                            if data:
                                found = _dig_props(json.loads(data))
                                if found: raw_list = found; break
                        except Exception: pass

                new_pg = 0
                for raw in raw_list:
                    uid = str(raw.get("SPID") or raw.get("id") or "")
                    if uid and uid in seen: continue
                    if uid: seen.add(uid)
                    cleaned = process(raw)
                    if cleaned.get("lat"):
                        all_cleaned.append(cleaned)
                        new_pg += 1
                    else: skipped += 1

                print(f"    new: {new_pg} | total: {len(all_cleaned)}")
                with open(OUTPUT_FILE, "w") as f:
                    json.dump(all_cleaned, f, indent=2, ensure_ascii=False)

                if not raw_list: break
                await asyncio.sleep(random.uniform(3, 7))

        await browser.close()
    print(f"\nDONE - Total properties: {len(all_cleaned)}")

    print("\n" + "=" * 60)
    print(f"DONE — {len(all_cleaned)} valid properties in {OUTPUT_FILE}")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(scrape())
