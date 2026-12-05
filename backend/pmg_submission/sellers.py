# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Who sold each note, read from its purchase order's page.

The collection records a seller on a purchase order only sometimes. Where
it does not, the order's own page names one: eBay's and Whatnot's order
pages both show a "Sold by" label followed by a link whose text is the
seller's id and whose address is the seller's page
(`https://www.ebay.com/usr/<id>`, `https://www.whatnot.com/user/<id>`).
The server sends that in the page itself, so a fetch of the page finds it.

Both sites need the owner signed in, and neither lets an automated browser
through, so -- as with PMG's cert pages -- a script is pasted into the
console of the owner's own browser, on a tab of that site. It reads the
site's orders one at a time and downloads the sellers as one JSON file.
It fetches only from that site's own origin, so the sign-in it carries
reaches nowhere else.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .console import PAUSE_MS


@dataclass(frozen=True)
class Site:
    """A marketplace whose order pages name the seller."""

    key: str
    #: The origin its order pages are served from; the script runs on a tab
    #: of this origin and fetches nothing else.
    origin: str
    #: The domain a seller's page must be under to be linked.
    domain: str
    #: How an order page's path begins (an inbox link is not an order).
    order_path: str


SITES = (
    Site("whatnot", "https://www.whatnot.com", "whatnot.com", "/order/"),
    Site("ebay", "https://order.ebay.com", "ebay.com", "/ord/"),
)


def site_of(order_url: str) -> Site | None:
    """The site an order page belongs to, or None when it is no order page."""
    parts = urlsplit(order_url)
    origin = f"{parts.scheme}://{parts.netloc}".lower()
    return next(
        (
            site
            for site in SITES
            if site.origin == origin and parts.path.startswith(site.order_path)
        ),
        None,
    )


def sellers_filename(invoice: str, site: Site) -> str:
    """The file a site's script downloads."""
    return f"pmg-{invoice}-sellers-{site.key}.json"


_TEMPLATE = """\
(async()=>{const urls=__URLS__;const origin=__ORIGIN__;const out=[];
const xp="//*[translate(normalize-space(text()),'SOLDBY','soldby')='sold by']"
+"/following::a[1]";
for(const p of urls){try{
const u=new URL(p);
if(u.origin!==origin){console.log(p,"SKIPPED: not "+origin);continue}
const r=await fetch(u,{credentials:"include"});const h=await r.text();
const d=new DOMParser().parseFromString(h,"text/html");
const a=d.evaluate(xp,d,null,XPathResult.FIRST_ORDERED_NODE_TYPE,null)
.singleNodeValue;
const seller=a?a.textContent.trim():"";const href=a?a.getAttribute("href"):"";
out.push({url:p,status:r.status,seller,href});
console.log(p,r.status,seller||"NO SELLER FOUND")
}catch(e){out.push({url:p,error:String(e)});console.log(p,"ERROR",e)}
await new Promise(s=>setTimeout(s,__PAUSE__))}
const a=document.createElement("a");
const blob=new Blob([JSON.stringify(out,null,1)],{type:"application/json"});
a.href=URL.createObjectURL(blob);
a.download=__FILE__;a.click();console.log("DONE - saved "+__FILE__)})()
"""


def seller_script(invoice: str, site: Site, order_urls: list[str]) -> str:
    """The JavaScript that reads the seller from each of a site's order pages."""
    urls = [url for url in order_urls if site_of(url) == site]
    return (
        _TEMPLATE.replace("__URLS__", json.dumps(urls))
        .replace("__ORIGIN__", json.dumps(site.origin))
        .replace("__PAUSE__", str(PAUSE_MS))
        .replace("__FILE__", json.dumps(sellers_filename(invoice, site)))
    )


def _seller_page(href: str, site: Site) -> str:
    """`href` when it is an https page under the site's domain, else empty."""
    parts = urlsplit(href)
    host = parts.netloc.lower()
    under = host == site.domain or host.endswith("." + site.domain)
    return href if parts.scheme == "https" and under else ""


#: How Whatnot shows the id of an account that has been closed.
_DEACTIVATED = re.compile(r"\.DEACTIVATED\.[0-9a-f-]+\.DEACTIVATED\.")


def read_sellers(paths: list[Path]) -> dict[str, tuple[str, str]]:
    """Each order page's seller id and seller page, from the scripts' files.

    An order whose page named no seller is left out; a seller page that is
    not on the order's own site is dropped, keeping the id. Whatnot links
    its sellers by path (`/user/<id>`), so a link is resolved against its
    order page first. A deactivated Whatnot account shows a placeholder for
    its id; it reads "(deactivated account)", unlinked.
    """
    found: dict[str, tuple[str, str]] = {}
    for path in paths:
        for record in json.loads(path.read_text(encoding="utf-8")):
            url = str(record.get("url") or "")
            site = site_of(url)
            seller = re.sub(r"\s+", " ", str(record.get("seller") or "")).strip()
            if site is None or not seller:
                continue
            href = str(record.get("href") or "")
            page = _seller_page(urljoin(url, href), site) if href else ""
            if _DEACTIVATED.fullmatch(seller):
                seller, page = "(deactivated account)", ""
            found[url] = (seller, page)
    return found
