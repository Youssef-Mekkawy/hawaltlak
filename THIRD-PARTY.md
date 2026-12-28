# Third-party software

The installable app contains these projects. Each keeps its own license.

| Project | License | Used for |
|---|---|---|
| Python | PSF-2.0 | Running the app |
| Tesseract OCR, and its `eng` and `ara` data | Apache-2.0 | Reading text |
| OpenCV | Apache-2.0 | Pictures |
| NumPy | BSD-3-Clause and others | Pictures |
| PDFium, pypdfium2 | BSD-3-Clause, Apache-2.0 | Opening PDFs |
| fpdf2 | LGPL-3.0 | Making PDFs |
| uharfbuzz (HarfBuzz) | Apache-2.0 (MIT) | Arabic text in PDFs |
| fontTools, Pillow, openpyxl | MIT, MIT-CMU, MIT | PDF and Excel export |
| SQLCipher, sqlcipher3 | BSD-3-Clause, zlib | Encrypted database |
| cryptography (OpenSSL) | Apache-2.0 or BSD-3-Clause (Apache-2.0) | Encryption |
| FastAPI, Starlette, Uvicorn, Pydantic | MIT, BSD-3-Clause, BSD-3-Clause, MIT | The local page |
| pywebview, pythonnet | BSD-3-Clause, MIT | The window |
| Microsoft WebView2 loader | BSD-3-Clause style | The window on Windows |
| Qt, PySide6 | LGPL-3.0 | The window on Linux |
| IBM Plex Sans Arabic, Alexandria | OFL-1.1 | Fonts |
| Tailwind CSS | MIT | Styles |

The app is a normal folder of files, so LGPL parts can be replaced with another version.
PyInstaller, which builds the app, allows this for programs under any license.
