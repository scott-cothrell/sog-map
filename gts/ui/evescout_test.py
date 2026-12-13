"""Standalone UI for inspecting the live EvE-Scout signatures response."""

#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gts.persistence.evescout import SIGNATURES_URL


class FetchThread(QThread):
    completed = Signal(str, str)

    def __init__(self, url: str):
        super().__init__()
        self.url = url

    def run(self) -> None:
        request = Request(
            self.url,
            headers={"Accept": "application/json", "User-Agent": "SOG-EvE-Scout-Test/0.1"},
        )
        try:
            with urlopen(request, timeout=20) as response:
                self.completed.emit(response.read().decode("utf-8"), f"HTTP {response.status}")
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            self.completed.emit(body, f"HTTP {exc.code}: {exc.reason}")
        except (URLError, TimeoutError, OSError) as exc:
            self.completed.emit("", f"Request failed: {exc}")


def _records(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("data", "signatures", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
    return []


class EvEScoutTestWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("EvE-Scout API Test")
        self.resize(1000, 760)

        root = QWidget(self)
        layout = QVBoxLayout(root)
        layout.addWidget(QLabel("EvE-Scout public signatures endpoint"))
        self.url_field = QLineEdit(SIGNATURES_URL)
        layout.addWidget(self.url_field)

        self.fetch_button = QPushButton("Fetch live response")
        self.fetch_button.clicked.connect(self.fetch)
        layout.addWidget(self.fetch_button)

        self.status = QLabel("Ready")
        layout.addWidget(self.status)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.output, 1)
        self.setCentralWidget(root)
        self._thread: FetchThread | None = None

    def fetch(self) -> None:
        if self._thread is not None and self._thread.isRunning():
            return
        url = self.url_field.text().strip()
        self.fetch_button.setEnabled(False)
        self.status.setText(f"Fetching {url} …")
        self._thread = FetchThread(url)
        self._thread.completed.connect(self.show_response)
        self._thread.finished.connect(self.fetch_finished)
        self._thread.start()

    def show_response(self, body: str, result: str) -> None:
        try:
            payload = json.loads(body)
            records = _records(payload)
            hub_counts = {"Thera": 0, "Turnur": 0}
            for row in records:
                if not isinstance(row, dict):
                    continue
                hub = str(row.get("out_system_name") or row.get("hub") or "").strip()
                for name in hub_counts:
                    if (hub.casefold() == name.casefold()
                            and row.get("completed") is True
                            and row.get("signature_type") == "wormhole"):
                        hub_counts[name] += 1
            summary = (
                f"{result} | top-level type: {type(payload).__name__} | "
                f"records: {len(records)} | Thera: {hub_counts['Thera']} | Turnur: {hub_counts['Turnur']}"
            )
            display = json.dumps(payload, indent=2, ensure_ascii=False)
        except json.JSONDecodeError as exc:
            summary = f"{result} | response is not JSON: {exc}"
            display = body
        self.status.setText(summary)
        self.output.setPlainText(display or "(empty response)")

    def fetch_finished(self) -> None:
        self.fetch_button.setEnabled(True)
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.deleteLater()


def main() -> int:
    app = QApplication.instance() or QApplication([])
    window = EvEScoutTestWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
