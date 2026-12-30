#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
export_pages.py - build static HTML dossier pages from rain.db for
Cloudflare Pages.

Reads each crag from the DB, computes conditions(), and renders a
self-contained HTML page (template-based, < 50 KB each) into _site/, plus an
index.html. Call after ingestion:

  python3 sandstone_rain.py update
  python3 export_pages.py

Static content (access / sleep / climb / bad-weather) for crags 2-9 uses
conservative placeholder text pending the manual fact-gathering pass.
"""

import os
import sqlite3
import sys
import shutil

import sandstone_rain as sr

DB = "rain.db"
OUT = "_site"

# Booking.com affiliate partner ID. Insert your real 'aid' when registered;
# '0' renders a clean non-affiliate link (no tracker).
BOOKING_AFFILIATE_ID = "0"


def booking_url(query):
    """Build a Booking.com search URL, area-specific, with affiliate aid."""
    base = "https://www.booking.com/searchresults.html"
    if BOOKING_AFFILIATE_ID and BOOKING_AFFILIATE_ID != "0":
        return (f"{base}?ss={query}&aid={BOOKING_AFFILIATE_ID}"
                "&group_children=0&no_rooms=1&selected_currency=EUR")
    return f"{base}?ss={query}"


# Google Analytics 4 measurement ID (G-XXXXXXX).
GA_MEASUREMENT_ID = "G-Y828SJXJWW"


def ga_snippet():
    """GA4 loader markup embedded into <head> of every page."""
    if not GA_MEASUREMENT_ID or GA_MEASUREMENT_ID == "0":
        return ""
    return (
        '<!-- Google tag (gtag.js) -->\n'
        '<script async src="https://www.googletagmanager.com/gtag/js?id=%s"></script>\n' % GA_MEASUREMENT_ID +
        '<script>\n'
        '  window.dataLayer = window.dataLayer || [];\n'
        '  function gtag(){dataLayer.push(arguments);}\n'
        '  gtag("js", new Date());\n'
        '  gtag("config", "%s");\n' % GA_MEASUREMENT_ID +
        '</script>'
    )


# per-crag content; short_text is the hero area line, area/region line.
# placeholders mark crags needing manual fact-gathering.
CRAG_INFO = {
    "srbsko": {
        "area": "Bohemian Karst · limestone valley under Karlštejn castle",
        "access": "From Prague by train + short walk — no car needed.",
        "access_steps": [
            ("Prague hl.n → Srbsko", " on the regional line S6 to Beroun. ~45 min."),
            ("Get off at Srbsko", " station, next to the Berounka river."),
            ("Walk ~15 min", " along the valley track to the crag base under Karlštejn. Flat and signed."),
            ("Last return", ": check the evening departure from Srbsko to Prague (Sunday schedules are shorter)."),
        ],
        "sleep": "Base yourself in Srbsko, Karlštejn village, or nearby Beroun.",
        "sleep_items": [
            "Karlštejn — pensions and guesthouses at the castle foot, English spoken, online booking.",
            "Beroun — larger town, more options + supermarket; regular trains back to Srbsko.",
            "Book ahead on weekends May–Sept; half-board is handy after a long day on rock.",
        ],
        "climb": "Srbsko is a classic limestone sandstone valley with routes across the grades plus trad sandstone nearby.",
        "climb_items": [
            "Sector highlights, grade spread and the full route list live on the climbing databases — linked rather than copied here.",
            "Respect Czech sandstone ethics (toprope-friendly, no bolts on many classics, soft sandstone rules).",
        ],
        "badweather": "Sandstone is closed when wet or frozen — check official status, not just the forecast.",
        "badweather_items": [
            "The local climbing association publishes current closures — always verify before going.",
            "If it rains: Karlštejn castle and the Český Kras museums are nearby indoor options.",
            "Use the area link on theCrag for the authoritative closure notice.",
        ],
        "winter": ("this region is primarily a spring–autumn crag. In cold, wet months sandstone "
                   "can stay closed for days."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/area/338594523",
        "booking_query": "Srbsko Czech Republic",
    },
    "hruba_skala": {
        "area": "Český ráj (Bohemian Paradise) · sandstone ‘rock town’ of towers",
        "access": "From Prague by direct train to Turnov + a walk or one stop west to Ktová — no car needed.",
        "access_steps": [
            ("Prague hl.n → Turnov", " direct R-train, ~1 h 50 min; several departures daily."),
            ("To the rocks", ": from Turnov follow red trail toward Valdštejn castle (past the Hlavatice viewpoint), or take the Turnov–Jičín line one stop to Ktová and start on the Golden Trail."),
            ("Wall / approach", " crags (Sedmihorky, Ktová area) are ~5–6 km southeast of Turnov."),
            ("Last return", ": check the evening Turnov→Prague departure in IDOS so you are not stranded (Sunday is shorter)."),
        ],
        "sleep": "Stay in Sedmihorky or Ktová near the main sectors, or in Turnov.",
        "sleep_items": [
            "EA Chateau Hotel Hrubá Skála — castle hotel on the sandstone, online booking, English site, half-board.",
            "Chata / pension options in Sedmihorky and Ktová via Booking.com (£hruba-skala).",
            "Book ahead on weekends May–Sept; the area is popular with Czech climbers.",
        ],
        "climb": "Hrubá Skála (Hruboskalsko) — hundreds of free-standing sandstone towers among pines.",
        "climb_items": [
            "Key sectors: Kapelník, Přední Skalák, Maják, Čertova ruka, Zámecká rokle. See theCrag for lists.",
            "Season: 1 Apr–31 Oct (CHKO Český ráj). Czech sandstone rules: top-rope only via fixed rings + textile slings, no chalk, climb only dry rock.",
        ],
        "badweather": "Sandstone is closed when wet or frozen — check official closures, not just the forecast.",
        "badweather_items": [
            "Czech Alpine Union (ČHS) publishes season rules and closures for Český ráj.",
            "Narrow indoor options nearby — Jičín and Hradec Králové have climbing walls as wet-day backup.",
            "Verify per-sector status on theCrag before going out.",
        ],
        "winter": ("season runs 1 Apr–31 Oct. Off-season, much of Hruboskalsko closes; treat winter visits "
                   "with caution."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/hruba-skala",
    },
    "prachov": {
        "area": "Český ráj (Bohemian Paradise) · Prachovské skály, near Jičín",
        "access": "From Prague by train to Jičín (via Turnov), then a short bus to the rocks — no car needed.",
        "access_steps": [
            ("Prague hl.n → Jičín", " change at Turnov or ride the Turnov–Jičín regionalline; ~2 h total."),
            ("Jičín → Prachov", " bus line 510 to ‘Holín, Prachov, Skalní město’, ~7–15 min; seasonal shuttle too."),
            ("Main entrance", " at Turistická chata Prachov; tickets bought on site (park opens ~07:00–19:00/20:00)."),
            ("Last return", ": check the evening bus/train from Jičín to Prague in IDOS — late departures are limited."),
        ],
        "sleep": "At the rocks or in Jičín, the nearest town.",
        "sleep_items": [
            "Turistická chata Prachov — guesthouse at the entrance, restaurant, online booking (Book a room).",
            "More pensions in Jičín town via Booking.com/Penziony.cz.",
            "Start early on weekends; the scenic loops draw many day visitors.",
        ],
        "climb": "Prachovské skály — a sandstone rock town with plateau lookouts and a long climbing tradition since 1907.",
        "climb_items": [
            "Sectors: Skalní město, Starý hrádek, Krkavčí skály, Přivýšina; grades across the range. See theCrag.",
            "Season 1 Apr–31 Oct. Czech sandstone ethics: climb from below, fixed rings + textile slings only, no chalk, dry rock only.",
        ],
        "badweather": "Sandstone is closed when wet or frozen — check official status.",
        "badweather_items": [
            "Official operator J.M. Schlik hosts climbing info at prachovskeskaly.cz; ČHS publishes seasonal bird closures.",
            "Wet-day backup: Horolezecká stěna Jičín climbing wall (indoor).",
            "Check per-sector closures on theCrag before driving up.",
        ],
        "winter": ("season runs 1 Apr–31 Oct for most towers. Winter visits limited; confirm closures."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/prachov",
    },
    "adrspach": {
        "area": "Adršpašsko-teplické skály · sandstone town, Broumovsko",
        "access": "From Prague by train with a change at Hradec Králové/Trutnov — no car needed.",
        "access_steps": [
            ("Prague hl.n → Adršpach", " change (e.g. Hradec Králové or Teplice nad Metují); ~3 h 15 min–3 h 30 min."),
            ("Adršpach station", " sits right at the entrance to the rock city — the easiest car-free arrival."),
            ("Walking/bus", " buses 377/371/360 serve the village; the entrance is a short walk from the stop."),
            ("Last return", ": last train Adršpach → Teplice Skaly ~20:14; verify evening connections in IDOS."),
        ],
        "sleep": "Stay in Adršpach village (Dolní Adršpach) or Teplice nad Metují.",
        "sleep_items": [
            "U Skalního potoka penzion — near the Teplické rocks, often entry included; online booking.",
            "Pension Skály, Teplice nad Metují — ~200 m from the entrance, family-run.",
            "More options in Teplice nad Metují; parking at Adršpach must be reserved online.",
        ],
        "climb": "Adršpach — part of the big Adršpašsko-teplické massif with classic towers.",
        "climb_items": [
            "Sectors: Křížový vrch, Nad Orlíkem, Vstupní rokle. See theCrag.",
            "Season 1 Jul–31 Dec (some trail-side sectors from 1 May); entry to scenic loops is paid — free for ČHS members.",
            "Strict sandstone rules: no chalk/ties, fixed rings + textile slings only, dry rock and daylight only.",
        ],
        "badweather": "Sandstone is closed when wet or frozen; birds close some walls seasonally.",
        "badweather_items": [
            "ČHS publishes the lezecká pravidla for Adršpašsko-teplické skály.",
            "Winter (Nov–Apr) is mostly closed to climbing in this region.",
            "Verify current per-sector status on theCrag before going out.",
        ],
        "winter": ("climbing season is 1 Jul–31 Dec, so the cold months are largely off; some sectors close for birds "
                   "from late December."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/adrspach",
        "booking_query": "Adrspach Czech Republic",
    },
    "teplice_nm": {
        "area": "Adršpašsko-teplické skály · sandstone valley at Teplice nad Metují",
        "access": "From Prague by train with a change, then a short ride to Skaly station — no car needed.",
        "access_steps": [
            ("Prague hl.n → Teplice nad Metují Skaly", " change via Hradec Králové/Trutnov; ~3 h 20 min."),
            ("Skaly station", " is one stop (or ~5–6 km walk) from Adršpach and beside the Teplické rocks."),
            ("From the village", " walk 10–15 min to the main entrances; bike paths 22 and 4036 connect the two towns."),
            ("Last return", ": last train from Teplice Skaly evening ~20:18; verify in IDOS."),
        ],
        "sleep": "Base in Teplice nad Metují — the largest selection of guesthouses near the rocks.",
        "sleep_items": [
            "Pension Skály — ~200 m from the entrance, online booking.",
            "U Skalního potoka — by the Teplické rocks, often entry included for guests.",
            "Many more pensions in town via Booking.com/Penziony.cz.",
        ],
        "climb": "Teplice nad Metují — sandstone with more wall/free-face climbing than Adršpach.",
        "climb_items": [
            "Sectors: Nad Orlíkem, Teplické údolí, Skalní a Chrámové náměstí, Krakonoše. See theCrag.",
            "Season 1 Jul–31 Dec; ethics similar to Saxon Switzerland — sparse fixed protection.",
            "Check per-sector closures on theCrag before heading out.",
        ],
        "badweather": "Sandstone is closed when wet or frozen — verify official status.",
        "badweather_items": [
            "ČHS publishes the Adršpašsko-teplické lezecká pravidla and closures.",
            "Trutnov has an indoor wall (Lezecká stěna SVČ) as a wet-day backup.",
            "Confirm current status on theCrag/official park page.",
        ],
        "winter": ("season runs 1 Jul–31 Dec; winter months are largely closed to climbing here."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/teplice-n-metuji",
        "booking_query": "Teplice nad Metuji Czech Republic",
    },
    "broumov": {
        "area": "Broumovské stěny · sandstone walls, Broumovsko",
        "access": "From Prague by train/bus to Broumov or Teplice nad Metují — no car needed.",
        "access_steps": [
            ("Prague → Broumov", " direct ARRIVA bus from Florenc (daily, ~4 h), or train via Pardubice."),
            ("Rail option", ": ČD to Teplice nad Metují (line hub), then train/bus on to Broumov."),
            ("To the walls", ": follow trails from Broumov town to the sectors (e.g. Hvězda). Nearest rail: Teplice n.M./Meziměstí."),
            ("Last return", ": afternoons can be thin on this quiet border region — confirm the last connection on IDOS."),
        ],
        "sleep": "Stay in Broumov town or nearby Teplice nad Metují.",
        "sleep_items": [
            "Vila Marcelka — rooms, garden, bike storage, English site, online booking.",
            "More options via Dům Hostů Klášter Broumov (hotel) and Booking.com/Penziony.cz.",
            "Quiet area; book ahead and ask for English at smaller pensions.",
        ],
        "climb": "Broumovské stěny — Czech sandstone with cracks, slabs and the characteristic sharp ‘kytky’ holds.",
        "climb_items": [
            "Sectors: Hvězda (many), Slavenské skály, Velká plošina Stěn. ~1,800 routes in the ČHS database.",
            "Traditional sandstone rules: fixed rings + textile slings only, no chalk, dry rock and daylight only.",
            "Season largely 1 Jul–31 Dec; confirm per-sector limits in the ČHS database.",
        ],
        "badweather": "Sandstone is closed when wet or frozen — verify per-sector status.",
        "badweather_items": [
            "ČHS publishes the Broumovské stěny rules and closures.",
            "Indoor backup: walls in Trutnov or Hradec Králové (check opening hours).",
            "Check current conditions (wet/dry per sector) before going out.",
        ],
        "winter": ("season runs mostly 1 Jul–31 Dec; winter months are largely closed to sandstone climbing."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/area/692068116",
    },
    "decin": {
        "area": "Labské pískovce (Elbe Sandstones) · base town Děčín, north Bohemia",
        "access": "Děčín is the rail gateway to the Elbe Sandstones — not a single crag. No car needed.",
        "access_steps": [
            ("Prague hl.n → Děčín hl.n", " direct train, ~1 h 20–40 min; several daily departures."),
            ("From Děčín", " regional trains/buses reach the sectors (e.g. Tisá, Ostrov, Rájec, Děčínský Sněžník)."),
            ("Plan as a base", ": pick your sector for the day, then take the small train/bus out and back."),
            ("Last return", ": verify the evening branch-line connection on IDOS before heading out."),
        ],
        "sleep": "Base yourself in Děčín town.",
        "sleep_items": [
            "Hotels and pensions in central Děčín; check Booking.com for the current stock.",
            "A base here keeps you within easy rail reach of several sandstone areas.",
            "Book on weekends; the town also serves day-trippers to Czech-Saxony Switzerland.",
        ],
        "climb": "Labské pískovce — the classic Elbe sandstone region, split by ČHS into nine areas.",
        "climb_items": [
            "Areas near Děčín: Ostrov, Rájec, Tisá, Děčínský Sněžník, Labské údolí.",
            "Traditional and sport sandstone climbing; strict ČHS rules (fixed rings + slings only, no chalk, dry rock).",
            "Printed guide: “Labské pískovce — Lezecký průvodce” (Hyngarová, Bořuta).",
        ],
        "badweather": "Sandstone is closed when wet or frozen — check closure status per sector.",
        "badweather_items": [
            "ČHS publishes the Labské pískovce region rules and seasonal limits.",
            "Indoor backup in Děčín: Lezecká stěna Bělá (Horoškola Děčín).",
            "Confirm per-sector status before leaving town.",
        ],
        "winter": ("warm-season climbing; sandstone stays closed after rain in cold months."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/area/247836147",
        "booking_query": "Decin Czech Republic",
    },
    "harrachov": {
        "area": "Krkonoše (Giant Mountains) · no significant outdoor crag at Harrachov itself",
        "access": "Harrachov is a ski town; treat it as a base for bouldering, not rock turning.",
        "access_steps": [
            ("Prague → Harrachov", " direct ARRIVA bus from Florenc, ~2 h; or train with a change."),
            ("Local note", ": there is no significant outdoor crag at Harrachov; powered climbing journeys leave for nearby sandstone regions."),
            ("Bouldering", ": CRUX 24 Boulder Harrachov (24/7) opened late 2026 for indoor/boulder sessions."),
            ("Day trips", ": Tisá / Labské pískovce are ~2–2.5 h to the southwest by public transport."),
        ],
        "sleep": "Harrachov has a full tourist infrastructure (ski resort + glass museum).",
        "sleep_items": [
            "Plenty of hotels and pensions in town — search Booking.com.",
            "Convenient base for winter sports and short tarmac errands.",
            "For actual sandstone climbing, stay closer to Tisá/Děčín instead.",
        ],
        "climb": "Honest note: Harrachov offers no significant outdoor climbing crag.",
        "climb_items": [
            "Krkonoše granite has a few protected sectors (e.g. Hranostají skála) — check ČHS and KRNAP rules.",
            "Winter ice climbing exists (e.g. Labský důl icefall).",
            "For sandstone, travel to Tisá or Labské pískovce.",
        ],
        "badweather": "Indoor and bouldering options cover the wet days; outdoor sandstone is elsewhere.",
        "badweather_items": [
            "CRUX 24 Boulder Harrachov — 24/7 self-serve bouldering, Kilterboard.",
            "ČHS + KRNAP govern the few granite sectors; check before climbing.",
            "Confirm per-sector status on theCrag/official ČHS page.",
        ],
        "winter": ("Harrachov is above all a winter-sports town; outdoor climbing is limited."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/area/2698792719",
    },
    "tisa": {
        "area": "Tiské stěny (Tisá Rocks) · hard sandstone near Ústí nad Labem / Děčín",
        "access": "Close to the Děčín rail line — reachable by a short train + walk or bus. No car needed.",
        "access_steps": [
            ("Prague hl.n → Děčín/Ústí", " direct train (~1 h 20–40 min)."),
            ("To Tisá", ": get off at Libouchec and walk ~3 km to the rocks, or take a bus from Ústí/Děčín toward Petrovice."),
            ("Entrance", ": tickets and conditions at Turistická chata Tisá; ČHS members enter the instructional trails free."),
            ("Last return", ": verify the evening branch bus/train on IDOS — service is sparse."),
        ],
        "sleep": "Stay at the rocks or in the village of Tisá.",
        "sleep_items": [
            "Turistická chata Tisá — hut at the rocks with restaurant (check opening days).",
            "Resort Tisá (country house) in the village center.",
            "More options in Děčín/Ústí if the huts are full.",
        ],
        "climb": "Tiské stěny — a compact, classic hard-sandstone area ideal for a day.",
        "climb_items": [
            "Sectors: Velké stěny, Malé stěny, Bürschlické stěny, Anglický parčík (low, good for beginners).",
            "Classics include Sťatý major and Winklerovy věže; ~1,000+ routes in the ČHS database.",
            "Czech sandstone rules: fixed rings + textile slings only, no chalk, dry rock, daylight only.",
        ],
        "badweather": "Sandstone is closed when wet or frozen — check current conditions.",
        "badweather_items": [
            "ČHS publishes the Tisá area rules and closures; Horydoly lists current wet/dry per sector.",
            "Indoor backup in Děčín: Lezecká stěna Bělá.",
            "Erosion-prone routes are off-limits — the list is available at the entrance/chata.",
        ],
        "winter": ("warm-season climbing; hard sand stays closed after rain and in cold wet months."),
        "satellite": "https://www.thecrag.com/en/climbing/czech-republic/tisa",
        "booking_query": "Tisa Czech Republic",
    },
}


# Campsite notes per crag slug. Most Czech campsites run May–September only —
# check opening dates before relying on them.
CAMPSITES = {
    "srbsko": [
        "Camp Srbsko — riverside camp directly in the village, short walk to the crag base.",
        "Autokemp Karlštejn — larger campsite with cabins, ~3 km down the valley.",
        "Kemp Ostrov (Zadní Třebaň) — island campsite on the Berounka, ~6 km up the valley.",
    ],
    "hruba_skala": [
        "Autocamp Sedmihorky — the main Český ráj campsite, ~9 km from Hrubá Skála (cabins, restaurant, swimming).",
        "Camping v Ráji – Palda (Rovensko pod Troskami) — campsite below Trosky castle.",
        "Bezkempu Hrubá Skála — small site in Hrubá Skála, pitches from ~250 CZK/night.",
        "Autocamp Semín pod Troskami, Camping Dolánky, Tábořiště Svitačka — smaller tent sites around Turnov.",
    ],
    "prachov": [
        "Autocamp Jinolice — campsite by the Jinolice ponds, a few minutes' walk to Prachov Rocks (pitches, cabins, swimming).",
        "Kemp Prachovská osma — campsite close to the rocks.",
        "Chatový tábor Jinolice — cabins by the ponds.",
    ],
    "adrspach": [
        "Autokemp Bučnice (Teplice nad Metují) — valley camp between the Teplice and Adršpach rocks, ~4 km from Adršpach; open 1 May–30 Sep.",
        "Kemp Stránský (Dolní Adršpach) — small campsite in the village, ~10 min from the rocks.",
        "Autokemp Loděnice (Zdoňov) — campsite with cabins ~5 km away.",
        "Caravanparking Adršpach — camper pitches in Dolní Adršpach.",
    ],
    "teplice_nm": [
        "Autokemp Bučnice — ~300 m from the Teplice Rocks entrance, ~4 ha by the Metuje river; open 1 May–30 Sep.",
        "Autokemp Loděnice (Zdoňov) — campsite with 33 cabins close to Teplice.",
        "Kemp Stránský (Dolní Adršpach) — small camp ~4 km away.",
    ],
    "broumov": [
        "Aerocamp Broumov — campsite on the airfield under Broumovské stěny, pitches and caravans, year-round.",
        "Kemp u Zámku Meziměstí — family campsite ~10 km from Broumov.",
        "Autokemp Bučnice (Teplice nad Metují) — larger camp ~12 km away.",
    ],
    "decin": [
        "Kemp Děčín — the town's main campsite, easy access by public transport.",
        "Kemp Formule Děčín — campsite on the edge of Děčín.",
        "Kemp Mezní Louka — in the heart of České Švýcarsko national park (~20 km north).",
        "Kemp a koupaliště Jetřichovice — campsite by the swimming pool in Jetřichovice.",
    ],
    "harrachov": [
        "Camping Jiskra Harrachov — year-round campsite with pitches and cabins.",
        "Autokemp Harrachov — town campsite with restaurant and Wi-Fi.",
    ],
    "tisa": [
        "Camp Tisá — small campsite near Tiské stěny (pitches, basic facilities, pets welcome).",
        "Kemp Děčín — ~13 km away in Děčín.",
        "Kemp Mezní Louka — ~15 km north in the national park.",
    ],
}


def _placeholder_info(name):
    return {
        "area": "Czech sandstone · see region page",
        "access": "Access notes under preparation — train/bus chain and last return to be confirmed.",
        "access_steps": [
            ("Direction", ": route from the nearest rail hub is being verified."),
            ("Last return", ": check the evening departure before planning the day."),
        ],
        "sleep": "Accommodation guide under preparation.",
        "sleep_items": [
            "Pensions and huts nearby — online booking where available.",
            "Book ahead on weekends and holidays; half-board common.",
        ],
        "climb": f"{name} is a sandstone area with routes across the grades.",
        "climb_items": [
            "Full route list and grade spread live on the climbing databases — linked rather than copied here.",
            "Respect Czech sandstone ethics; check local access rules.",
        ],
        "badweather": "Sandstone is closed when wet or frozen.",
        "badweather_items": [
            "Official closure status — always verify before going.",
            "Consider an indoor wall or scenic alternative in wet weather.",
        ],
        "winter": ("this region is primarily a warm-season crag; sandstone can stay "
                   "closed for days after rain."),
    }


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/svg+xml" href="favicon.svg">
<title>{name} — crag dossier &amp; dry-rock conditions</title>
<meta name="description" content="Car-free sandstone climbing guide to {name}, Czechia: getting there by train, where to sleep, what to climb, current dry-rock conditions, and bad-weather plans.">
<style>
  :root{{
    --sand:#E8DFD0;--rock:#4A4240;--rock-deep:#2E2A29;--lichen:#6E7B52;
    --lichen-light:#8FA276;--clay:#A45C3C;--paper:#FAF6EE;--warn:#B76E2A;
    --line:#D8CCB8;
  }}
  *{{box-sizing:border-box}} html{{scroll-behavior:smooth}}
  body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--rock-deep);background:var(--paper);line-height:1.55}}
  .wrap{{max-width:840px;margin:0 auto;padding:0 20px}}
  header.hero{{background:linear-gradient(135deg,var(--rock) 0%,var(--rock-deep) 55%,var(--lichen) 130%);color:var(--sand);padding:42px 0 30px}}
  .hero .kicker{{font-size:.8rem;letter-spacing:.16em;text-transform:uppercase;color:var(--lichen-light);margin:0 0 10px}}
  .hero h1{{font-size:clamp(1.7rem,5vw,2.6rem);margin:0 0 6px;color:#fff}}
  .hero .area{{font-size:1.05rem;color:var(--sand);opacity:.92}}
  .hero .meta{{margin-top:16px;font-size:.9rem;color:var(--lichen-light)}}
  .hero .meta b{{color:var(--sand)}}
  .rule{{margin:18px 0 0;padding:12px 16px;border-left:4px solid var(--clay);background:rgba(255,255,255,.06);font-style:italic}}
  .rule .cs{{display:block;font-style:normal;font-size:.85rem;color:var(--lichen-light);margin-top:4px}}
  section{{background:#fff;border-bottom:1px solid var(--line);padding:30px 0}}
  section h2{{font-size:1.25rem;margin:0 0 6px;color:var(--rock)}}
  section .lead{{color:#6b6257;margin:0 0 18px}}
  section .sub-h{{font-size:1rem;margin:24px 0 4px;color:var(--rock)}}
  .cond{{border:1px solid var(--line);border-radius:12px;overflow:hidden;background:#fff}}
  .cond .bar{{display:flex;align-items:center;gap:12px;padding:14px 18px;color:#fff;font-weight:600}}
  .cond .bar.warn{{background:var(--warn)}}
  .cond .bar.ok{{background:var(--lichen)}}
  .cond .bar .st{{font-size:.78rem;text-transform:uppercase;letter-spacing:.1em;opacity:.9;margin-left:auto}}
  .cond .facts{{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:1px;background:var(--line)}}
  .cond .fact{{background:#fff;padding:14px 16px}}
  .cond .fact .k{{font-size:.72rem;text-transform:uppercase;letter-spacing:.08em;color:#8b8171}}
  .cond .fact .v{{font-size:1.25rem;font-weight:700;color:var(--rock-deep);margin-top:2px}}
  .cond .fact .v small{{font-size:.8rem;font-weight:500;color:#8b8171}}
  .src{{font-size:.78rem;color:#8b8171;padding:10px 16px;background:#fbf7ef}}
  ul.clean{{list-style:none;margin:0;padding:0}}
  ul.clean li{{padding:10px 0;border-bottom:1px solid #f0e9db}}
  ul.clean li:last-child{{border-bottom:none}}
  ul.clean .step{{display:inline-block;min-width:24px;color:var(--lichen);font-weight:700}}
  .btn{{display:inline-block;margin-top:8px;padding:10px 16px;border-radius:8px;background:var(--rock);color:#fff;text-decoration:none;font-weight:600;font-size:.92rem;border:1px solid var(--rock)}}
  .btn:hover{{background:var(--rock-deep)}}
  .btn.liche{{background:var(--lichen);border-color:var(--lichen)}}
  .btn.liche:hover{{background:var(--lichen-light)}}
  .winter{{background:#f0f4ea;border-left:4px solid var(--lichen);padding:12px 16px;border-radius:6px;font-size:.92rem}}
  a{{color:var(--lichen);text-decoration-color:var(--liche-light)}}
  a:hover{{color:var(--clay)}}
  footer{{background:var(--rock-deep);color:var(--sand);padding:30px 0;margin-top:36px;font-size:.78rem}}
  footer .foot-grid{{display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:24px}}
  footer h3{{margin:0 0 8px;font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;color:var(--lichen-light)}}
  footer p{{margin:0 0 8px;line-height:1.5}}
  footer ul{{list-style:none;margin:0;padding:0}}
  footer li{{margin:4px 0}}
  footer a{{color:var(--sand);text-decoration-color:var(--lichen)}}
  footer a:hover{{color:#fff}}
  @media (max-width:640px){{ footer .foot-grid{{grid-template-columns:1fr}} }}
  @media (max-width:520px){{ .cond .facts{{grid-template-columns:repeat(2,1fr)}} }}
  @media (prefers-reduced-motion:reduce){{ html{{scroll-behavior:auto}} }}
  .home-link{{position:fixed;top:14px;left:16px;z-index:50;display:inline-flex;align-items:center;gap:6px;padding:8px 12px;border-radius:999px;background:rgba(42,38,36,.72);color:var(--sand);text-decoration:none;font-size:.86rem;font-weight:600;border:1px solid rgba(233,223,208,.35);backdrop-filter:blur(4px)}}
  .home-link span{{font-size:1.1rem;line-height:1}}
  .home-link:hover{{background:var(--rock-deep);color:#fff;border-color:var(--lichen)}}
  .donate{{position:relative;margin-top:16px;font-size:.8rem;font-family:inherit}}
  .donate-btn{{display:inline-flex;align-items:center;gap:6px;padding:8px 12px;border-radius:999px;border:1px solid rgba(255,255,255,.25);background:#3a3634;color:#fff;font-family:inherit;font-size:.8rem;font-weight:600;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.3);backdrop-filter:blur(4px)}}
  .donate-btn:hover{{background:#4a4542;color:#fff}}
  .donate-btn .heart{{color:#e0342a}}
  .donate-pop{{position:absolute;left:0;bottom:calc(100% + 8px);width:260px;background:#2E2A29;color:#E8DFD0;border:1px solid #4a4542;border-radius:10px;padding:12px;box-shadow:0 8px 24px rgba(0,0,0,.4)}}
  .donate-pop h3{{margin:0 0 6px;font-size:.7rem;font-weight:600;text-transform:uppercase;letter-spacing:.08em;color:#8FA276}}
  .donate-pop code{{display:block;word-break:break-all;font-size:.72rem;line-height:1.45;background:#1f1c1b;border-radius:6px;padding:8px;color:#E8DFD0;user-select:all}}
  .donate-copy{{margin-top:8px;width:100%;padding:7px 10px;border-radius:8px;border:0;background:#6E7B52;color:#fff;font-family:inherit;font-size:.78rem;font-weight:600;cursor:pointer}}
  .donate-copy:hover{{background:#55603f}}
</style>
{ga}
</head>
<body>

<a class="home-link" href="index.html" aria-label="Back to all crags">
  <span>‹</span> All crags
</a>

<header class="hero">
  <div class="wrap">
    <p class="kicker">Sandstone crag · Czechia</p>
    <h1>{name}</h1>
    <p class="area">{area}</p>
    <div class="meta"><b>Nearest weather station:</b> {station_name} · {distance:.1f}&nbsp;km</div>
    <p class="rule">
      “Lezení je povoleno jen na suchých skalách.”
      <span class="cs">Climbing is permitted only on dry rock. The verdict below is an estimate, not a permit.</span>
    </p>
  </div>
</header>

<section id="conditions">
  <div class="wrap">
    <h2>Dry-rock conditions</h2>
    <p class="lead">Based on hourly precipitation from the Czech Hydrometeorological Institute (CHMI) open data.</p>
    <div class="cond">
      <div class="bar {barclass}">
        {headline}
        <span class="st">Estimate</span>
      </div>
      <div class="facts">
        <div class="fact"><div class="k">Last rain</div><div class="v">{last_rain}</div></div>
        <div class="fact"><div class="k">Rain 24 h</div><div class="v">{rain24} <small>mm</small></div></div>
        <div class="fact"><div class="k">Rain 72 h</div><div class="v">{rain72} <small>mm</small></div></div>
        <div class="fact"><div class="k">Temp</div><div class="v">{temp} <small>°C</small></div></div>
      </div>
      <div class="src">{src_text}</div>
    </div>
  </div>
</section>

<section id="access">
  <div class="wrap">
    <h2>Getting there, car-free</h2>
    <p class="lead">{access}</p>
    <ul class="clean">
{access_items}
    </ul>
    <a class="btn" href="https://idos.idnes.cz/vlakyautobusymhdvse/spojeni/" target="_blank" rel="noopener">Plan the journey on IDOS</a>
  </div>
</section>

<section id="sleep">
  <div class="wrap">
    <h2>Where to sleep &amp; how to book</h2>
    <p class="lead">{sleep}</p>
    <ul class="clean">
{sleep_items}
    </ul>
    <h3 class="sub-h">Campsites</h3>
    <ul class="clean">
{campsite_items}
    </ul>
    <a class="btn liche" href="{booking_url}" target="_blank" rel="noopener nofollow sponsored">See stays nearby</a>
  </div>
</section>

<section id="climb">
  <div class="wrap">
    <h2>What to climb</h2>
    <p class="lead">{climb}</p>
    <ul class="clean">
{climb_items}
    </ul>
    <a class="btn" href="{thecrag_url}" target="_blank" rel="noopener">Routes on theCrag</a>
  </div>
</section>

<section id="badweather">
  <div class="wrap">
    <h2>Bad weather &amp; closure status</h2>
    <p class="lead">{badweather}</p>
    <ul class="clean">
{badweather_items}
    </ul>
    <a class="btn" href="{thecrag_url}" target="_blank" rel="noopener">Check closure status</a>
  </div>
</section>

<section id="winter">
  <div class="wrap">
    <div class="winter">
      <b>Winter note</b> — {winter}
    </div>
  </div>
</section>

<footer>
  <div class="wrap">
    <div class="foot-grid">
      <div>
        <h3>About</h3>
        <p>Dry-rock conditions for <b>{name}</b> and other Czech sandstone crags, based on hourly CHMI rainfall records. Verdicts are estimates — always climb only on dry rock.</p>
      </div>
      <div>
        <h3>Sources</h3>
        <ul>
          <li><a href="https://opendata.chmi.cz/" target="_blank" rel="noopener">CHMI open data</a> — precipitation</li>
          <li><a href="https://www.thecrag.com/" target="_blank" rel="noopener">theCrag</a> — routes &amp; closures</li>
          <li><a href="https://www.horosvaz.cz/" target="_blank" rel="noopener">ČHS rules</a> — sandstone ethics</li>
          <li><a href="https://idos.cz/" target="_blank" rel="noopener">IDOS</a> — trains &amp; buses</li>
        </ul>
      </div>
      <div>
        <h3>Legal</h3>
        <p>Information only, no warranty. Climbing is at your own risk.</p>
        <p>© 2026 Czech sandstone climbing · MIT</p>
        <p><a href="contact.html">Contact</a></p>
      </div>
    </div>
    <div class="donate" id="donate">
      <button class="donate-btn" type="button" aria-expanded="false"><span class="heart">♥</span> Donate</button>
      <div class="donate-pop" hidden>
        <h3>Bitcoin (BTC)</h3>
        <code id="btc-addr">bc1qyl855jqzewsewlrpz0zvd4z369vc563vtapfdy</code>
        <button class="donate-copy" type="button">Copy address</button>
      </div>
    </div>
  </div>
</footer>
<script>
(function(){{
  var d = document.getElementById('donate');
  var b = d.querySelector('.donate-btn');
  var p = d.querySelector('.donate-pop');
  var c = d.querySelector('.donate-copy');
  b.addEventListener('click', function(){{
    p.hidden = !p.hidden;
    b.setAttribute('aria-expanded', String(!p.hidden));
  }});
  c.addEventListener('click', function(){{
    var addr = document.getElementById('btc-addr').textContent;
    if (navigator.clipboard) navigator.clipboard.writeText(addr).then(function(){{
      c.textContent = 'Copied!';
      setTimeout(function(){{ c.textContent = 'Copy address'; }}, 1600);
    }});
  }});
}})();
</script>
</body>
</html>
"""


INDEX_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/svg+xml" href="favicon.svg">
<title>Czech sandstone climbing · How dry the rock is?</title>
<style>
  body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:#2E2A29;color:#E8DFD0;line-height:1.55}}
  .wrap{{max-width:900px;margin:0 auto;padding:40px 20px}}
  h1{{font-size:2rem;margin:0 0 6px;color:#fff}}
  p.sub{{color:#8FA276;margin:0 0 26px}}
  table{{width:100%;border-collapse:collapse;background:#3a3634;border-radius:10px;overflow:hidden}}
  th{{text-align:left;padding:12px 14px;color:#C9BCA4;font-size:.75rem;text-transform:uppercase;letter-spacing:.08em;border-bottom:1px solid #4a4542}}
  td{{padding:12px 14px;border-bottom:1px solid #423d3a}}
  tr:last-child td{{border-bottom:none}}
  a{{color:#E8DFD0;text-decoration:underline;text-underline-offset:3px;text-decoration-thickness:2px;text-decoration-color:#8FA276;font-weight:600}}
  a:hover{{color:#fff;text-decoration-color:#6E7B52}}
  .verdict{{display:inline-block;font-size:.8rem;font-weight:700;padding:2px 10px;border-radius:999px}}
  .ok{{background:#6E7B52;color:#fff}}.warn{{background:#B76E2A;color:#fff}}
  .rule{{margin-top:22px;font-style:italic;color:#C9BCA4;font-size:.9rem}}
  .sep{{border:0;border-top:1px solid #4a4542;margin:40px 0 28px}}
  .head-icons{{display:flex;align-items:center;gap:14px;margin:0 0 6px}}
  .head-icons svg{{height:34px;width:auto;display:block;flex:none}}
  .head-icons .flag{{border-radius:3px;box-shadow:0 2px 6px rgba(0,0,0,.35)}}
  .head-icons h1{{margin:0;font-weight:300;letter-spacing:-.01em}}
  .site-title{{color:#fff}}
  .title-sep{{display:inline-block;width:1px;height:.8em;background:#8FA276;margin:0 14px;vertical-align:-.05em}}
  .site-tagline{{color:#C9BCA4;font-weight:300;font-size:.82em}}
  .rule-line{{display:flex;align-items:center;gap:8px;margin:0 0 6px}}
  #sandstone-rules h2{{color:#fff;font-size:1.35rem;margin:0 0 8px}}
  #sandstone-rules summary{{cursor:pointer;list-style:none;display:flex;align-items:center;gap:10px;user-select:none}}
  #sandstone-rules summary::-webkit-details-marker{{display:none}}
  #sandstone-rules summary::before{{content:"▸";color:#8FA276;font-size:1.15rem;line-height:1;display:inline-block;transition:transform .15s}}
  #sandstone-rules[open] summary::before{{transform:rotate(90deg)}}
  #sandstone-rules summary h2{{margin:0}}
  #sandstone-rules[open] summary{{margin-bottom:8px}}
  #sandstone-rules .sub{{color:#C9BCA4;margin:0 0 18px;font-size:.95rem}}
  ol.rules{{margin:0 0 20px;padding-left:22px}}
  ol.rules li{{margin:10px 0;padding-left:4px;line-height:1.6}}
  footer{{background:#252221;color:#C9BCA4;padding:30px 0;margin-top:36px;font-size:.78rem}}
  footer .foot-grid{{display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:24px}}
  footer h3{{margin:0 0 8px;font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;color:#8FA276}}
  footer p{{margin:0 0 8px;line-height:1.5}}
  footer ul{{list-style:none;margin:0;padding:0}}
  footer li{{margin:4px 0}}
  footer a{{color:#E8DFD0;font-weight:400;text-decoration-color:#8FA276}}
  footer a:hover{{color:#fff}}
  @media (max-width:640px){{ footer .foot-grid{{grid-template-columns:1fr}} }}
  .donate{{position:relative;margin-top:16px;font-size:.8rem;font-family:inherit}}
  .donate-btn{{display:inline-flex;align-items:center;gap:6px;padding:8px 12px;border-radius:999px;border:1px solid rgba(255,255,255,.25);background:#3a3634;color:#fff;font-family:inherit;font-size:.8rem;font-weight:600;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.3);backdrop-filter:blur(4px)}}
  .donate-btn:hover{{background:#4a4542;color:#fff}}
  .donate-btn .heart{{color:#e0342a}}
  .donate-pop{{position:absolute;left:0;bottom:calc(100% + 8px);width:260px;background:#2E2A29;color:#E8DFD0;border:1px solid #4a4542;border-radius:10px;padding:12px;box-shadow:0 8px 24px rgba(0,0,0,.4)}}
  .donate-pop h3{{margin:0 0 6px;font-size:.7rem;font-weight:600;text-transform:uppercase;letter-spacing:.08em;color:#8FA276}}
  .donate-pop code{{display:block;word-break:break-all;font-size:.72rem;line-height:1.45;background:#1f1c1b;border-radius:6px;padding:8px;color:#E8DFD0;user-select:all}}
  .donate-copy{{margin-top:8px;width:100%;padding:7px 10px;border-radius:8px;border:0;background:#6E7B52;color:#fff;font-family:inherit;font-size:.78rem;font-weight:600;cursor:pointer}}
  .donate-copy:hover{{background:#55603f}}
</style>
{ga}
</head>
<body>
<div class="wrap">
  <div class="head-icons">
    <svg class="flag" viewBox="0 0 120 80" role="img" aria-label="Flag of the Czech Republic">
      <rect width="120" height="40" fill="#ffffff"/>
      <rect y="40" width="120" height="40" fill="#D7141A"/>
      <polygon points="0,0 52,40 0,80" fill="#11457E"/>
    </svg>
    <h1><span class="site-title">Czech sandstone climbing</span><span class="title-sep" aria-hidden="true"></span><span class="site-tagline">How dry the rock is?</span></h1>
  </div>
  <p class="sub">Hourly rain records from CHMI open data → drying estimates per crag.</p>
  <table>
    <thead>
      <tr><th>Crag</th><th>Conditions</th><th>Station</th><th>Dist.</th><th>Rain 24 h</th><th>Last rain</th></tr>
    </thead>
    <tbody>
{items}
    </tbody>
  </table>
  <p class="rule">Verdicts are estimates. Official rule: “Lezení je povoleno jen na suchých skalách” — climb only on dry rock. Data source: CHMI open data.</p>

  <hr class="sep">
  <details id="sandstone-rules" open>
    <summary><h2>Sandstone climbing rules (ČHS)</h2></summary>
    <p class="sub">The official Czech rules for climbing on sandstone — what every visitor must follow.</p>
    <ol class="rules">
      <li><b>Climb only on dry rock.</b> Wet or damp sandstone loses strength and is easily damaged — this is the single most important rule.</li>
      <li><b>No chalk, magnesium or any friction powder.</b> It is not part of the sandstone tradition and lowers the value of the ascent.</li>
      <li><b>Leave the rock unchanged.</b> Do not carve, grind or add holds; do not damage the surface with a rope — use raps or lower a partner with protection.</li>
      <li><b>Protection must not hurt the rock.</b> Only slings (slingettes), fixed rings and bolted protection allowed. Cams, wedges, pegs and other expanding devices are banned on Czech sandstone.</li>
      <li><b>Climb from the ground up, no pre-inspection from a rope.</b> Free-climbing only, without artificial aids; using ladders, trees or pulling on the rope is not sport climbing.</li>
      <li><b>Respect closures and access.</b> Use only designated climbing areas and approaches; follow signs placed by landowners and nature protection.</li>
      <li><b>Bolts and fixed gear are maintained by the local commission (OVK).</b> Treat them carefully — when top-roping, use your own carabiner at the anchor and lower off when finished.</li>
      <li><b>Report problems.</b> Tell the local climbing commission (OVK) or administrator if you find damaged or unsafe fixed protection.</li>
    </ol>
    <p class="sub"><b>Grade scales:</b> routes use the Saxon scale (grade I and up, subgrades VIIa/b/c onward); boulder problems use the Fontainebleau scale (Fb). Climbing styles: On Sight (OS), Flash, Redpoint (RP), Pinkpoint (PP), Absolutely Free (AF), Top-rope (TR).</p>
    <p class="rule">Official document: <a href="https://www.horosvaz.cz/res/archive/003422.pdf?seek=1312359965" target="_blank" rel="noopener">Pravidla lezení v pískovcových skalních oblastech v Čechách (ČHS, PDF, Czech, original)</a></p>
  </details>
</div>
<footer>
  <div class="wrap">
    <div class="foot-grid">
      <div>
        <h3>About</h3>
        <p>Dry-rock conditions for Czech sandstone crags, based on hourly CHMI rainfall records. Verdicts are estimates — always climb only on dry rock.</p>
      </div>
      <div>
        <h3>Sources</h3>
        <ul>
          <li><a href="https://opendata.chmi.cz/" target="_blank" rel="noopener">CHMI open data</a> — precipitation</li>
          <li><a href="https://www.thecrag.com/" target="_blank" rel="noopener">theCrag</a> — routes &amp; closures</li>
          <li><a href="https://www.horosvaz.cz/" target="_blank" rel="noopener">ČHS rules</a> — sandstone ethics</li>
          <li><a href="https://idos.cz/" target="_blank" rel="noopener">IDOS</a> — trains &amp; buses</li>
        </ul>
      </div>
      <div>
        <h3>Legal</h3>
        <p>Information only, no warranty. Climbing is at your own risk.</p>
        <p>© 2026 Czech sandstone climbing · MIT</p>
        <p><a href="contact.html">Contact</a></p>
      </div>
    </div>
    <div class="donate" id="donate">
      <button class="donate-btn" type="button" aria-expanded="false"><span class="heart">♥</span> Donate</button>
      <div class="donate-pop" hidden>
        <h3>Bitcoin (BTC)</h3>
        <code id="btc-addr">bc1qyl855jqzewsewlrpz0zvd4z369vc563vtapfdy</code>
        <button class="donate-copy" type="button">Copy address</button>
      </div>
    </div>
  </div>
</footer>
<script>
(function(){{
  var d = document.getElementById('donate');
  var b = d.querySelector('.donate-btn');
  var p = d.querySelector('.donate-pop');
  var c = d.querySelector('.donate-copy');
  b.addEventListener('click', function(){{
    p.hidden = !p.hidden;
    b.setAttribute('aria-expanded', String(!p.hidden));
  }});
  c.addEventListener('click', function(){{
    var addr = document.getElementById('btc-addr').textContent;
    if (navigator.clipboard) navigator.clipboard.writeText(addr).then(function(){{
      c.textContent = 'Copied!';
      setTimeout(function(){{ c.textContent = 'Copy address'; }}, 1600);
    }});
  }});
}})();
</script>
</body>
</html>
"""


CONTACT_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/svg+xml" href="favicon.svg">
<title>Contact — Czech sandstone climbing</title>
<style>
  body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;background:#2E2A29;color:#E8DFD0;line-height:1.55}}
  .wrap{{max-width:640px;margin:0 auto;padding:40px 20px}}
  a{{color:#E8DFD0;text-decoration:underline;text-underline-offset:3px;text-decoration-thickness:2px;text-decoration-color:#8FA276;font-weight:600}}
  a:hover{{color:#fff;text-decoration-color:#6E7B52}}
  h1{{font-size:2rem;margin:0 0 6px;color:#fff}}
  p.sub{{color:#8FA276;margin:0 0 26px}}
  form{{display:flex;flex-direction:column;gap:14px;background:#3a3634;border:1px solid #4a4542;border-radius:12px;padding:18px}}
  label{{display:block;font-size:.8rem;color:#C9BCA4;margin-bottom:4px}}
  input,textarea{{width:100%;box-sizing:border-box;padding:10px 12px;background:#2E2A29;border:1px solid #4a4542;border-radius:8px;color:#E8DFD0;font-family:inherit;font-size:.95rem}}
  input:focus,textarea:focus{{outline:2px solid #6E7B52;border-color:#6E7B52}}
  textarea{{resize:vertical;min-height:120px}}
  button{{padding:10px 18px;border-radius:999px;border:0;background:#6E7B52;color:#fff;font-family:inherit;font-size:.9rem;font-weight:600;cursor:pointer}}
  button:hover{{background:#55603f}}
  .sent{{background:#2f3a26;border:1px solid #6E7B52;border-radius:10px;padding:12px 14px;margin:0 0 18px;color:#d7e6c5}}
</style>
{ga}
</head>
<body>
<div class="wrap">
  <p class="sub"><a href="index.html">‹ Back to all crags</a></p>
  <h1>Contact</h1>
  <p class="sub">Questions, feedback, or a closure that should be listed? Drop a line.</p>
  <div class="sent" id="sent" hidden>Thanks! Your message has been sent.</div>
  <form action="https://formsubmit.co/andrei@veselov.cc" method="POST">
    <input type="hidden" name="_subject" value="Contact form — sandstone-czech.fyi">
    <input type="hidden" name="_captcha" value="false">
    <input type="hidden" name="_template" value="table">
    <input type="hidden" name="_next" value="https://sandstone-czech.fyi/contact.html?sent=1">
    <input type="text" name="_honey" style="display:none" aria-hidden="true" tabindex="-1" autocomplete="off">
    <div>
      <label for="name">Name</label>
      <input id="name" name="name" type="text" required maxlength="120">
    </div>
    <div>
      <label for="email">Email</label>
      <input id="email" name="email" type="email" required maxlength="160">
    </div>
    <div>
      <label for="message">Message</label>
      <textarea id="message" name="message" rows="6" required maxlength="4000"></textarea>
    </div>
    <div><button type="submit">Send message</button></div>
  </form>
</div>
<script>
(function(){{
  if (location.search.indexOf('sent=1') !== -1) {{
    var el = document.getElementById('sent');
    if (el) el.hidden = false;
  }}
}})();
</script>
</body>
</html>
"""


def _cond_block(c):
    if c["status"] == "NO_DATA":
        return ("Conditions: no data yet", "warn", "n/a", "n/a", "n/a", "n/a",
                "No precipitation data recorded yet for this station.")
    if c["status"] == "STALE":
        headline = "Conditions: data stale — treat with caution"
        barclass = "warn"
    elif c["label"].startswith("WET") or c["label"] == "POSSIBLY WET":
        headline = "Conditions: wet"
        barclass = "warn"
    else:
        headline = f"Conditions: {c['label']}"
        barclass = "ok"

    if c["since_h"] is None:
        last_rain = "—"
    else:
        sl = c["since_h"]
        if sl == 1:
            last_rain = "1 h ago"
        elif sl < 24:
            last_rain = f"{int(sl)} h ago"
        else:
            last_rain = f"{int(sl)} h ago"
    rain24 = f"{c['rain24']:.1f}"
    rain72 = f"{c['rain72']:.1f}"
    temp = f"{c['temp']:.0f}" if c["temp"] is not None else "—"

    stale_txt = f"Data last updated ~{c['stale_h']:.0f} h ago. " if c.get("stale") else ""
    if c.get("unreliable24", 0) > 0 or c.get("unreliable72", 0) > 0:
        rel = ("Low-reliability values present within the window. " if not c.get("uncertain_recent")
               else "Possible rain of reduced reliability in the window — be conservative. ")
    else:
        rel = ""
    src_text = (f"Station {c['station']}. Data source: CHMI open data (UTC). "
                f"{stale_txt}{rel}Rock strength is reduced for several days after rain; "
                "check official closure status before you go.")
    return headline, barclass, last_rain, rain24, rain72, temp, src_text


def _li(items):
    out = []
    for i, txt in enumerate(items, 1):
        out.append(f'      <li><span class="step">{i}</span> {txt}</li>')
    return "\n".join(out)


def _ul(items):
    return "\n".join(f"      <li>{t}</li>" for t in items)


def build_one(conn, slug):
    row = conn.execute(
        "SELECT name, station_wsi, station_name, distance_km, dry_window_h "
        "FROM crag WHERE slug=?", (slug,)).fetchone()
    if not row:
        return None, None
    name, wsi, sname, dist, win = row
    c = sr.conditions(conn, wsi, win)
    c["station"] = sname

    info = CRAG_INFO.get(slug, _placeholder_info(name))
    thecrag_url = info.get(
        "satellite",
        "https://www.thecrag.com/en/climbing/czechia/")
    # area-specific Booking query: prefer the human-readable crag name / district
    bquery = info.get("booking_query", name)

    (headline, barclass, last_rain, rain24, rain72, temp,
     src_text) = _cond_block(c)

    html = TEMPLATE.format(
        name=name, area=info["area"], station_name=sname, distance=dist,
        headline=headline, barclass=barclass, last_rain=last_rain,
        rain24=rain24, rain72=rain72, temp=temp, src_text=src_text,
        access=info["access"],
        access_items=_li([b + e for b, e in info["access_steps"]]),
        sleep=info["sleep"], sleep_items=_ul(info["sleep_items"]),
        campsite_items=_ul(CAMPSITES.get(slug, [])),
        climb=info["climb"], climb_items=_ul(info["climb_items"]),
        badweather=info["badweather"],
        badweather_items=_ul(info["badweather_items"]),
        winter=info["winter"], thecrag_url=thecrag_url,
        booking_url=booking_url(bquery), ga=ga_snippet(),
    )
    return html, c


def _index_badge(c):
    """Return the CSS badge class for the index list based on the verdict.
    WET/POSSIBLY WET/stale/data-stale -> warn (orange); LIKELY DRY -> ok (green).
    """
    if not c or c["status"] == "NO_DATA":
        return "warn"
    lbl = c["label"]
    if lbl.startswith("WET") or lbl == "POSSIBLY WET":
        return "warn"
    if c["status"] == "STALE":
        return "warn"
    return "ok"


def main():
    os.makedirs(OUT, exist_ok=True)
    conn = sqlite3.connect(DB)
    slugs = [r[0] for r in conn.execute("SELECT slug FROM crag ORDER BY slug")]
    if not slugs:
        print("! no crags in DB - run: update")
        return

    index_items = []
    count = 0
    for slug in slugs:
        html, c = build_one(conn, slug)
        if not html:
            print(f"  ! {slug}: no row")
            continue
        path = os.path.join(OUT, f"{slug}.html")
        with open(path, "w") as f:
            f.write(html)
        print(f"  {slug}.html  ({len(html)} bytes): {c['label'] if c else '?'}")

        crag_row = conn.execute(
            "SELECT station_name, distance_km FROM crag WHERE slug=?",
            (slug,)).fetchone()
        stn = crag_row[0] if crag_row else ""
        dist = f"{(crag_row[1] or 0):.1f} km" if crag_row else ""

        badge = _index_badge(c)
        verdict = c["label"].split(" (")[0] if c else "?"
        name_link = (f'<a href="{slug}.html">'
                     f'{slug.replace("_", " ").title()}</a>')
        verdict_cell = f'<span class="verdict {badge}">{verdict}</span>'
        rain24 = f"{c['rain24']:.1f} mm" if c and c["status"] != "NO_DATA" else "—"
        last = f"{c['since_h']:.0f} h" if c and c.get("since_h") is not None else "—"
        index_items.append(
            f"      <tr><td>{name_link}</td><td>{verdict_cell}</td>"
            f"<td>{stn}</td><td>{dist}</td><td>{rain24}</td><td>{last}</td></tr>")
        count += 1

    with open(os.path.join(OUT, "index.html"), "w") as f:
        f.write(INDEX_TEMPLATE.format(items="\n".join(index_items), ga=ga_snippet()))

    with open(os.path.join(OUT, "contact.html"), "w") as f:
        f.write(CONTACT_TEMPLATE.format(ga=ga_snippet()))

    # Cloudflare Pages build-output files: charset + sensible static caching.
    # The broad rule only sets a default for pages; binary assets that are
    # served with a text/html content-type under nosniff are rejected by
    # browsers (e.g. an SVG favicon), so give them their real MIME type.
    headers = (
        "/*\n"
        "  X-Content-Type-Options: nosniff\n"
        "  Cache-Control: public, max-age=3600\n"
        "/favicon.svg\n"
        "  Content-Type: image/svg+xml\n"
        "/index.html\n"
        "  Content-Type: text/html; charset=utf-8\n"
        "/*.html\n"
        "  Content-Type: text/html; charset=utf-8\n"
        "/*.png\n"
        "  Content-Type: image/png\n"
        "/*.svg\n"
        "  Content-Type: image/svg+xml\n"
    )
    with open(os.path.join(OUT, "_headers"), "w") as f:
        f.write(headers)

    shutil.copy("assets/favicon.svg", os.path.join(OUT, "favicon.svg"))

    print(f"\nbuilt {count} pages in {OUT}/")


if __name__ == "__main__":
    main()