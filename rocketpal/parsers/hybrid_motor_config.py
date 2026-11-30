# Copyright (C) 2023-2026  BEARS e.V. and contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

from rocketpal.core.library_entry import LibraryEntry
from rocketpal.parsers.motor_config import MotorConfig, MotorType
from rocketpal.utilities.config_calc import grainCom, grainDensity


class HybridMotorConfig(MotorConfig):
    def __init__(self, data: dict) -> None:
        self.extend_field_links(
            [
                ("dry_mass", float),  # in kg
                ("dry_inertia", list),
                ("nozzle_radius", float),  # in m
                ("throat_radius", float),  # in m
                ("prop_mass", float),  # in kg
                ("grain_number", int),
                ("grain_outer_radius", float),  # in m
                ("grain_initial_inner_radius", float),  # in m
                ("grain_initial_height", float),  # in m
                ("grain_separation", float),  # in m
                ("burn_time", float),  # in s
                ("nozzle_position", float),  # in m
                ("oxidizer_tank_position", float),  # in m
                ("oxidizer_tank_radius", float),  # in m
                ("oxidizer_tank_height", float),  # in m
                ("oxidizer_flux_time", float),  # in s
                ("oxidizer_liquid_mass", float),  # in kg
                ("oxidizer_gas_mass", float),  # in kg
                ("oxidizer_liquid_mass_flow_rate", float),  # in kg/s
                ("oxidizer_gas_mass_flow_rate", float),  # in kg/s
                # TODO make mass flow rates accept Path to csv files for non-constant mass flow
                ("oxidizer_liquid_density", float),  # in kg/m³
                ("oxidizer_gas_density", float),  # in kg/m³
                ("total_impulse_standard_deviation_factor", float),
            ]
        )
        super().__init__(data)

        # Sanity check
        if self.motor_type != MotorType.HYBRID:  # type: ignore
            raise ValueError(
                f"{__class__.__name__} attempted to load with mismatched motor type {self.motor_type}!"  # type: ignore
            )

        # Calculate grain density in kg/m³
        self.grain_density: float = grainDensity(
            self.prop_mass,  # type: ignore
            self.grain_number,  # type: ignore
            self.grain_initial_height,  # type: ignore
            self.grain_outer_radius,  # type: ignore
            self.grain_initial_inner_radius,  # type: ignore
        )

        # Calculate center of mass positions in m
        self.grains_center_of_mass_position: float = grainCom(
            self.grain_number,  # type: ignore
            self.grain_initial_height,  # type: ignore
            self.grain_separation,  # type: ignore
        )
        self.center_of_dry_mass_position: float = self.grains_center_of_mass_position

    @classmethod
    def new_default(cls, id: str) -> LibraryEntry:
        return HybridMotorConfig(
            {
                "id": id,
                "motor_type": "hybrid",
                "thrust_curve_filename": "Cesaroni_6800M3700-P.eng",
                "dry_mass": 2.760,
                "dry_inertia": [0.0, 0.0, 0.0],
                "nozzle_radius": 0.033,
                "throat_radius": 0.011,
                "prop_mass": 3.019,
                "grain_number": 6,
                "grain_outer_radius": 0.033,
                "grain_initial_inner_radius": 0.015,
                "grain_initial_height": 0.120,
                "grain_separation": 0.005,
                "burn_time": 1.83,
                "nozzle_position": 0.0,
                "oxidizer_tank_position": 0.4,
                "oxidizer_tank_radius": 0.1236,
                "oxidizer_tank_height": 0.4,
                "oxidizer_flux_time": 5.0,
                "oxidizer_liquid_mass": 5.0,
                "oxidizer_gas_mass": 0.0,
                "oxidizer_liquid_mass_flow_rate": 1.0,
                "oxidizer_gas_mass_flow_rate": 0.0,
                "oxidizer_liquid_density": 1220.0,
                "oxidizer_gas_density": 1.9277,
                "total_impulse_standard_deviation_factor": 0.1,
            }
        )
