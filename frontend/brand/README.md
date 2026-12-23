# ClassObjects pictures

The sources of the pictures in `frontend/public`. The build does not copy
this folder; it copies `public`.

| Source                  | Picture                                                                                                                        | Size          |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------ | ------------- |
| `avatar.html`           | `public/brand/classobjects-avatar.png`, the square picture (GitHub profile, avatars)                                           | 1000 × 1000   |
| `profile.html`          | `public/brand/classobjects-profile.png`, the avatar in a round gold border, transparent outside it, for round profile pictures | 1000 × 1000   |
| `banner.html`           | `public/brand/classobjects-social.png`, the banner (GitHub social preview)                                                     | 1280 × 640    |
| `shop-banner.html`      | `public/brand/classobjects-shop.png`, the banner for customers (storefronts, business listings)                                | 1280 × 640    |
| `public/brand/bimi.svg` | `public/brand/classobjects-logo.png`, the logo alone, for profile pictures cropped to a circle                                 | 1000 × 1000   |
| `public/favicon.svg`    | itself, and `public/favicon-32.png` and `public/apple-touch-icon.png` (180 × 180, square corners)                              |               |
| `public/favicon.svg`    | `public/brand/logo.svg`, a copy: the logo left of the site's name in every header                                              | 36 × 36 shown |
| `public/favicon.svg`    | `public/brand/bimi.svg`, the logo mail apps show beside the domain's mail (BIMI)                                               | square        |

`bimi.svg` is the favicon in the SVG Tiny Portable/Secure profile that BIMI
(Brand Indicators for Message Identification) accepts. In that form it has:

- `version="1.2" baseProfile="tiny-ps"`;
- a `<title>`;
- square corners (a mail app crops to its own circle or rounded square);
- gradient positions as fractions;
- `stroke-opacity` where the favicon has `opacity`, which the profile lacks.

The domain's DNS names it in a TXT record at `default._bimi`:
`v=BIMI1; l=https://classobjects.com/brand/bimi.svg; a=;`. The `a=` stays
empty until a mark certificate (VMC or CMC) is bought; without one, Gmail
and Apple Mail do not show the logo. BIMI needs DMARC at `p=quarantine` or
`p=reject`.

`logo.svg` has the same name on every installation, so a site shows its own
logo by replacing that file; nothing in the code names ClassObjects.

`profile.html` shows `avatar.html` itself inside its border, so a change to
the avatar is made there only, and both pictures are then remade.

`banner.html` is `avatar.html`'s scene beside the name and tagline: the
same notes, coins and tilt. `shop-banner.html` is `banner.html` with words
for customers in place of the project's name and stack. A change to the
scene is made in all three.

`classobjects-logo.png` is `bimi.svg` shown at 1000 × 1000: its square
background fills the corners, and the note and coin stay inside the circle
a profile picture is cropped to.

The notes and coins are original designs, not any real issuer's, and each
note carries a SPECIMEN overprint.

## Making a picture

The scenes are drawn by the script in the page, so a picture is a
screenshot of the page in Chrome at exactly its size:

1. Open the file in Chrome.
2. Open DevTools (F12).
3. Turn on the device toolbar (Ctrl+Shift+M).
4. Set the size from the table.
5. Choose _Capture screenshot_ from the toolbar's menu.

`profile.html` needs a transparent page, which the toolbar does not give:
run Chrome with `--headless=new --default-background-color=00000000
--window-size=1000,1000 --screenshot=` and the picture's full path, then the
page's `file:///` address.

For the PNG favicons, show `favicon.svg` the same way at 32 × 32 and, with
its background's `rx="14"` set to `0`, at 180 × 180.
