# Copyright (C) 2023-2026  BEARS e.V. and contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

import typing as t

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget


class CloseableWindowWidget(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.close_pressed = Signal(t.Any)  # type: ignore
        self._children_to_close: list[CloseableWindowWidget] = []

    def closeEvent(self, event):
        # Close children
        for child in self._children_to_close:
            child.close()

        # Tell possible parents that we are about to close this window
        self.close_pressed.emit(self)  # type: ignore

        # Close this window
        event.accept()

    def add_child_to_close(self, child: CloseableWindowWidget):
        self._children_to_close.append(child)
        child.close_pressed.connect(self._child_close_pressed)  # type: ignore
        self.setDisabled(True)

    def _child_close_pressed(self, child):
        self._children_to_close.remove(child)
        if len(self._children_to_close) == 0:
            self.setDisabled(False)
