# Copyright (C) 2023-2026  BEARS e.V. and contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

from enum import StrEnum

from rocketpal.core.library_entry import LibraryEntry


class MotorType(StrEnum):
    SOLID = "solid"
    HYBRID = "hybrid"
    LIQUID = "liquid"


class MotorConfig(LibraryEntry):
    def __init__(self, data: dict) -> None:
        self.extend_field_links(
            [
                ("motor_type", MotorType),
                ("thrust_curve_filename", str),
            ]
        )
        super().__init__(data)

    @classmethod
    def new_default(cls, id: str) -> LibraryEntry:
        return MotorConfig(
            {
                "id": id,
                "motor_type": "solid",
                "thrust_curve_filename": "Cesaroni_6800M3700-P.eng",
            }
        )
