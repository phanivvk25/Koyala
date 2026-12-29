# Assets

| File | Used by |
|---|---|
| `koyala-banner.png` | Top of the repository README and the wiki Home page. 2560 × 1280 (1280 × 640 at 2×). |
| `koyala-banner.html` | Editable source of the banner (HTML + inline SVG). |

The same PNG can be set as the repository's social preview (link previews on Slack, X, WhatsApp): **Settings → General → Social preview → Edit → Upload an image**. It is already 2:1 and under GitHub's 1 MB limit.

## Banner design

- **Motif:** a koel (*koyal*, the bird Koyala is named after) perched at dawn: a calm, hopeful image, not a clinical one. The rings behind it read as both the koel's song and being listened to.
- **Type:** Fraunces (wordmark, closing line), Inter (body), Noto Sans Devanagari and Noto Sans Telugu, all from Google Fonts (SIL Open Font License).
- **Colour:** ink `#1B2A33`, muted `#55656E`, teal `#2E7A6B`, coral `#E27556` on a warm cream gradient.
- **Copy:** the four product promises and "You're not alone." in English, Hindi and Telugu, the three launch languages.

## Re-exporting the PNG

Edit `koyala-banner.html`, then render it at 2× with any Chromium-based browser:

```bash
chromium --headless --hide-scrollbars --force-device-scale-factor=2 \
  --window-size=1280,640 --virtual-time-budget=3000 \
  --screenshot=docs/assets/koyala-banner.png "file://$PWD/docs/assets/koyala-banner.html"
```
