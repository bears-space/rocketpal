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
                ("motor_type", str),
            ]
        )
        super().__init__(data)

    def get_motor_type(self) -> MotorType:
        return MotorType(self.motor_type)  # type: ignore

    @classmethod
    def new_default(cls, id: str) -> LibraryEntry:
        return MotorConfig(
            {
                "id": id,
                "motor_type": "solid",
            }
        )
