# World Wide Services

Local snapshot of [worldwideservice.eu](https://worldwideservice.eu/) captured on 27 November 2026. It includes the English, French, Ukrainian, Arabic and Tagalog routes, including right-to-left layout for Arabic.

## Open

- Double-click `start.cmd`, then open `http://127.0.0.1:4174` for the full local site. Node.js 20 or newer is required. You can also run `npm start` in this folder.
- Open `preview.html` directly in a browser for the shareable homepage. Its styles, fonts, images and background video are embedded. The Google Maps embed uses an internet connection. This file is a homepage design preview with section links and the mobile menu.

## Files

| Folder or file | Contents |
| --- | --- |
| `index.html`, `html/` | Original HTML responses, with one directory per route |
| `css/` | Original minified stylesheets, including the compiled Tailwind utilities and responsive rules |
| `javascript/` | Original frontend bundles and the local preview adapter |
| `images/` | Original images, icons, logos and responsive AVIF variants |
| `fonts/` | Font files and locale-specific subsets |
| `videos/` | Hero video and public testimonial stream manifests, video segments and audio |
| `libraries/` | Public widget scripts, styles and captured review data |
| `assets/` | Next.js route payloads, asset inventory, sitemap and remaining static files |
| `verification/` | Live and local Chromium frames and measurable image comparisons |
| `tools/` | Optional capture, export and verification scripts |

The full preview serves the original public pages and their browser interactions from localhost. The public portal entry screens are included as visual previews. Forms and account operations have local submissions disabled. Google Maps stays embedded from Google. The original `404` responses are archived in `html/`, including the sitemap and navigation links that returned that status. `assets/inventory.json` records missing upstream files alongside the downloaded assets.

## Verify

Run `npm run check` to validate the page inventory, original frontend dependencies and downloaded asset sizes. The screenshot measurements are in `verification/visual-checks.json`. Chromium may reuse a larger cached responsive image on localhost, which can change the measured pixels while both original image candidates remain available in the archive.

The optional Python tools need `lxml`, `beautifulsoup4`, `playwright` and `Pillow` as applicable. Start the local server before running `tools/export-preview.py` or `tools/verify.py`. The capture tools use `curl.exe` and keep their temporary inputs under `.source/`.
