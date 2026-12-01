# Copyright (C) 2023-2026  BEARS e.V. and contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

from uuid import uuid4

from rocketpal.core.library import Library
from rocketpal.core.library_entry import LibraryEntry
from rocketpal.parsers.hybrid_motor_config import HybridMotorConfig
from rocketpal.parsers.motor_config import MotorConfig, MotorType
from rocketpal.parsers.solid_motor_config import SolidMotorConfig


class MotorLibrary(Library):
    def load_entry(self, data: dict) -> LibraryEntry:
        # Load as generic MotorConfig first to determine motor_type, then load matching class
        motor_config = MotorConfig(data)
        match motor_config.motor_type:  # type: ignore
            case MotorType.SOLID:
                return SolidMotorConfig(data)
            case MotorType.HYBRID:
                return HybridMotorConfig(data)
            case _:
                raise ValueError(f"Unsupported motor type {motor_config.motor_type}!")  # type: ignore

        # Fallback
        return motor_config

    def new_entry(self) -> LibraryEntry:
        id = str(uuid4())
        # TODO support selecting which motor type to instance
        entry = SolidMotorConfig.new_default(id)
        self.entries[id] = entry
        self.save()
        return entry
