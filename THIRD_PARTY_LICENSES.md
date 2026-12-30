# Third-Party Software and Dependency Licenses

`score-omr` itself is released under the **MIT License**. It invokes or depends on the following local open-source software and Python libraries:

| Component | Version (tested) | License | Purpose |
|---|---|---|---|
| **Audiveris** | 5.11.0 | AGPL-3.0 | Core OMR engine (invoked as external CLI subprocess) |
| **MuseScore Studio 4** | 4.7.8 | GPL-3.0 | Score import validation, layout rendering (MSCZ/PDF/PNG/MIDI) |
| **OpenJDK** | 25.0.3 LTS (bundled in Audiveris) | GPL-2.0 with Classpath Exception | JVM runtime for Audiveris |
| **OpenCV (`opencv-python-headless`)** | 5.1.0 | Apache-2.0 | Image preprocessing, deskew, staff/system detection, visual validation |
| **Pillow** | 13.0.0 | MIT-CMU | Image I/O and EXIF auto-orientation |
| **NumPy** | 2.4.6 | BSD-3-Clause | Numerical array operations |
| **SciPy** | 1.17.1 | BSD-3-Clause | Signal and image utilities |
| **PyMuPDF** | 2.3 | AGPL-3.0 | Multi-page PDF rasterization and PDF assembly |
| **lxml** | 6.2.1 | BSD-3-Clause | Lossless MusicXML parsing, merging, and Class-A XML patching |
| **music21** | 10.5.3 | BSD-3-Clause | Read-only MusicXML music-theory sanity check |
| **PyYAML** | 6.0.5 | MIT | YAML configuration loading |
| **FastAPI / Uvicorn / Jinja2** | 0.170 / 0.58 / 3.1 | MIT / BSD-3-Clause | Local human review Web UI |
| **pytest / httpx** | 9.2 / 0.29 | MIT / BSD-3-Clause | Automated testing |

Note: Audiveris (AGPL-3.0), MuseScore (GPL-3.0), and PyMuPDF (AGPL-3.0) carry copyleft obligations when redistributed or hosted as a network service. Please review their respective licenses before commercial redistribution.
