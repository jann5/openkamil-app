# Third-party notices

OpenKamil's own code is under the [PolyForm Shield License 1.0.0](LICENSE.md). The components below belong to their authors and keep their own licenses. Most of them are not stored in this repository: `uv` and `npm` download them during setup.

## Stored in this repository

| What | Where | License |
| --- | --- | --- |
| DejaVu Sans fonts | `src/openkamil/czcionki/` | Bitstream Vera and Arev license, text next to the files |
| Instrument Sans font | `desktop/grafika/` | SIL OFL 1.1, text in `desktop/grafika/OFL.txt` |
| Tool icons from [Simple Icons](https://simpleicons.org) | `web/aplikacja/src/ui/` | CC0-1.0 |
| Tool logos from [gilbarbara/logos](https://github.com/gilbarbara/logos) | `web/aplikacja/src/ui/` | CC0-1.0 |
| ChatGPT icon from [LobeHub Icons](https://github.com/lobehub/lobe-icons) | `web/aplikacja/src/ui/` | MIT, © LobeHub |
| Icons from [Phosphor](https://phosphoricons.com) | `web/aplikacja/` | MIT, © Phosphor Icons |
| Landscape photos | `web/aplikacja/` | [Unsplash License](https://unsplash.com/license): [mountain](https://unsplash.com/photos/view-of-mountain-PdGBci-4jR8), [desert](https://unsplash.com/photos/brown-desert-under-blue-sky-during-daytime-GkIGSLW04Nc) |

Names and logos of other products (Slack, Microsoft Teams, Outlook, Google, ChatGPT, Claude and others) are trademarks of their owners. They only show which tools OpenKamil works with. An icon's license does not cover the trademark. The OpenKamil name and logo belong to the OpenKamil project.

## Interface (`web/aplikacja`)

Shipped with the app: react and react-dom (MIT), @phosphor-icons/react (MIT), lucide-react (ISC), and the fonts Instrument Sans, Newsreader and IBM Plex Mono (SIL OFL 1.1). Used only for building: vite, @vitejs/plugin-react (MIT), typescript (Apache-2.0), lightningcss (MPL-2.0) and their dependencies under MIT, Apache-2.0, BSD-3-Clause and ISC. Exact versions: `web/aplikacja/package-lock.json`.

## Desktop app (`desktop`)

Electron (MIT, with Chromium and Node.js under their own licenses, included in the built app) and electron-builder (MIT). Their dependencies use MIT, ISC, BSD, Apache-2.0, BlueOak-1.0.0, 0BSD, Python-2.0 and WTFPL. Exact versions: `desktop/package-lock.json`.

## Python packages

From `uv.lock`. Notes on licenses with extra conditions:

- `psycopg` and `psycopg-binary` are LGPL-3.0-only. OpenKamil uses them unchanged as separate, replaceable packages.
- `certifi` and `tqdm` are MPL-2.0 (`tqdm` also MIT), used unchanged.
- The ready-made wheels of `av` and `pillow-heif` on PyPI include FFmpeg with x264 and x265, libheif, libde265 (LGPL-3.0) and x265 (GPL-2.0-or-later). These libraries are not in this repository. The OpenKamil app for Mac does not use the copies from the wheels: `desktop/biblioteki_bez_gpl.sh` builds FFmpeg 7.1.6 (LGPL-2.1-or-later), libheif 1.23.7 and libde265 1.1.3 (both LGPL-3.0-or-later) from unmodified sources without x264 and x265, and `desktop/bez-gpl.js` stops a build that contains x264 or x265. The license texts and links to the sources are in the app, in `Contents/Resources/kamil/_internal/licencje`. Anyone who distributes another build together with the original wheels (for example for Windows or a Docker image) has to follow the licenses of x264 and x265.

| Package | Version | License |
| --- | --- | --- |
| alembic | 1.20.1 | MIT |
| annotated-doc | 0.0.7 | MIT |
| annotated-types | 0.8.0 | MIT |
| anyio | 4.16.0 | MIT |
| av | 15.1.0 | BSD-3-Clause |
| certifi | 2026.11.20 | MPL-2.0 |
| cffi | 2.1.1 | MIT-0 |
| charset-normalizer | 3.5.3 | MIT |
| click | 8.5.1 | BSD-3-Clause |
| colorama | 0.4.6 | BSD-3-Clause |
| coloredlogs | 15.0.1 | MIT |
| contourpy | 1.4.0 | BSD-3-Clause |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| ctranslate2 | 4.9.4 | MIT |
| cycler | 0.12.1 | BSD |
| et-xmlfile | 2.0.0 | MIT |
| fastapi | 0.167.0 | MIT |
| faster-whisper | 1.2.1 | MIT |
| filelock | 4.7.0 | MIT |
| flatbuffers | 26.12.11 | Apache-2.0 |
| fonttools | 4.69.1 | MIT |
| fsspec | 2026.9.0 | BSD-3-Clause |
| h11 | 0.16.0 | MIT |
| hf-xet | 1.8.2 | Apache-2.0 |
| httpcore | 1.0.9 | BSD-3-Clause |
| httpcore2 | 2.18.1 | BSD-3-Clause |
| httptools | 0.9.0 | MIT |
| httpx | 0.29.0 | BSD-3-Clause |
| httpx2 | 2.18.1 | BSD-3-Clause |
| httpx2-jsfetch | 1.0 | BSD-3-Clause |
| huggingface-hub | 2.8.0 | Apache-2.0 |
| humanfriendly | 10.1 | MIT |
| idna | 3.21 | BSD-3-Clause |
| iniconfig | 2.3.1 | MIT |
| kiwisolver | 1.5.1 | BSD |
| lxml | 6.2.1 | BSD-3-Clause |
| mako | 1.4.3 | MIT |
| markdown-it-py | 4.4.0 | MIT |
| markupsafe | 3.0.4 | BSD-3-Clause |
| matplotlib | 3.11.2 | PSF (matplotlib) |
| mdurl | 0.1.2 | MIT |
| microsoft-copilot-sdk | 2.0.16 | MIT |
| mpmath | 1.3.0 | BSD |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| onnxruntime | 1.19.2 | MIT |
| openpyxl | 3.1.5 | MIT |
| opentelemetry-api | 1.46.1 | Apache-2.0 |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pandas | 3.1.2 | BSD-3-Clause |
| pillow | 13.0.0 | MIT-CMU |
| pillow-heif | 1.9.0 | BSD-3-Clause |
| pluggy | 1.7.0 | MIT |
| protobuf | 7.37.1 | BSD-3-Clause |
| psycopg | 3.3.10 | LGPL-3.0-only |
| psycopg-binary | 3.3.10 | LGPL-3.0-only |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic-core | 2.50.5 | MIT |
| pydantic-settings | 2.16.4 | MIT |
| pygments | 2.21.0 | BSD-2-Clause |
| pymysql | 1.2.4 | MIT |
| pyobjc-core | 13.1 | MIT |
| pyobjc-framework-applicationservices | 13.1 | MIT |
| pyobjc-framework-cocoa | 13.1 | MIT |
| pyobjc-framework-coretext | 13.1 | MIT |
| pyobjc-framework-quartz | 13.1 | MIT |
| pyparsing | 3.3.3 | MIT |
| pypdf | 7.3.1 | BSD-3-Clause |
| pypdfium2 | 5.16.0 | BSD-3-Clause, Apache-2.0, dependency licenses |
| pyreadline3 | 3.6.1 | BSD-3-Clause |
| pytest | 9.2.0 | MIT |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| python-docx | 1.2.0 | MIT |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| python-pptx | 1.0.2 | MIT |
| pywinpty | 3.1.2 | MIT |
| pyyaml | 6.0.4 | MIT |
| reportlab | 5.1.3 | BSD |
| ruff | 0.17.7 | MIT |
| segno | 1.6.6 | BSD |
| slack-bolt | 1.31.1 | MIT |
| slack-sdk | 3.50.0 | MIT |
| sqlalchemy | 2.1.10 | MIT |
| starlette | 1.10.0 | BSD-3-Clause |
| sympy | 1.14.0 | BSD |
| tokenizers | 0.23.3 | Apache-2.0 |
| tqdm | 4.70.2 | MPL-2.0 AND MIT |
| truststore | 0.10.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.5 | MIT |
| tzdata | 2026.6 | Apache-2.0 |
| uvicorn | 0.56.0 | BSD-3-Clause |
| uvloop | 0.24.0 | Apache-2.0 OR MIT |
| watchfiles | 1.3.0 | MIT |
| websockets | 17.4 | BSD-3-Clause |
| xlrd | 2.0.2 | BSD |
| xlsxwriter | 3.3.6 | BSD-2-Clause |
