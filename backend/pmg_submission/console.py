# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The script pasted into the browser console to save every cert page.

PMG's cert pages sit behind a Cloudflare check that refuses any client but
a person's own browser: a plain HTTP request gets 403, and a browser driven
by automation loops on "Verify you are human". So the pages are read from
inside the owner's browser, from a tab already showing a cert page: there
`fetch` is same-origin and carries the clearance that tab earned.

The script reads the pages one at a time, 1.5 seconds apart, keeps each
page's visible text and the image addresses in its HTML, and downloads the
lot as one JSON file. It sends nothing anywhere else: each path is resolved
against PMG's site and skipped unless it stays there, so the sign-in it
carries reaches no other origin (and `invoice.read_invoice_csv` already
refuses a cert number that is not `INVOICE-LINE`).
"""

from __future__ import annotations

import json

from .invoice import LineItem

#: The pause between pages, in milliseconds: one person's pace, not a crawl.
PAUSE_MS = 1500

_TEMPLATE = """\
(async()=>{const paths=__PATHS__;const out=[];
for(const p of paths){try{
const u=new URL(p,"https://www.pmgnotes.com");
if(u.origin!=="https://www.pmgnotes.com"){console.log(p,"SKIPPED: not PMG");continue}
const r=await fetch(u,{credentials:"include"});const h=await r.text();
const d=new DOMParser().parseFromString(h,"text/html");
const flat=h.replace(/\\\\\\//g,"/");
const imgs=[...new Set(flat.match(/https:\\/\\/ccg-imaging[^"'\\s)<>\\\\]+/g)||[])];
d.querySelectorAll("script,style,noscript,header,footer,nav").forEach(e=>e.remove());
const m=d.querySelector("main")||d.body;
out.push({path:p,status:r.status,title:d.title,imgs,
text:(m?m.textContent:"").replace(/\\s+/g," ").trim().slice(0,4000)});
console.log(p,r.status,imgs.length+" images")
}catch(e){out.push({path:p,error:String(e)});console.log(p,"ERROR",e)}
await new Promise(s=>setTimeout(s,__PAUSE__))}
const a=document.createElement("a");
const blob=new Blob([JSON.stringify(out,null,1)],{type:"application/json"});
a.href=URL.createObjectURL(blob);
a.download=__FILE__;a.click();console.log("DONE - saved "+__FILE__)})()
"""


def certs_filename(invoice: str) -> str:
    """The file the console script downloads."""
    return f"pmg-{invoice}-certs.json"


def console_script(items: list[LineItem]) -> str:
    """The JavaScript that saves every line item's cert page."""
    invoice = items[0].invoice
    return (
        _TEMPLATE.replace("__PATHS__", json.dumps([item.cert_path for item in items]))
        .replace("__PAUSE__", str(PAUSE_MS))
        .replace("__FILE__", json.dumps(certs_filename(invoice)))
    )
