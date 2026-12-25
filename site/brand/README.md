# Portwright brand kit

Use **Portwright** in prose and `portwright` for the CLI and repository. The folded P pairs a mint loop with a violet stem. Keep its proportions and leave a quarter of the tile width clear around it.

| File | Use |
| --- | --- |
| [Vector mark](portwright.svg) | Scalable app mark and favicon |
| [Square PNG](logo.png) | 1024 × 1024, avatars and presentations |
| [Touch icon](icon.png) | 180 × 180 |
| [README banner](banner.png) | 1920 × 495, rounded transparent corners |
| [Social preview](social.png) | 1280 × 640, GitHub Settings → General → Social preview and Open Graph |
| [Ribbon](wave.svg) | Decorative background only |
| [Walkthrough](walkthrough.gif) | 1200 × 540, the three commands on an example app |

**Palette:** ink `#0B1526`, paper `#F6FAFF`, mint `#73EFD1`, sky `#42A2FF`, violet `#9486FF`. Reserve amber `#FFCF91` for warnings on ink. Use dark teal `#006F61` for links on light backgrounds.

**Type:** Segoe UI for headings and prose, Cascadia Mono for commands. Use system defaults where those fonts are unavailable. Fonts are not redistributed.

To regenerate on Windows with these fonts, install `@resvg/resvg-js` in a separate tooling folder and set `NODE_PATH` to its `node_modules`. Run `node scripts/brand.cjs`, then `python scripts/demo.py` with Pillow installed. Neither dependency is required to run Portwright.
