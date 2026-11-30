# Copyright (C) 2023-2026  BEARS e.V. and contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

from rocketpal.parsers.hybrid_motor_config import HybridMotorConfig


def test_serialize():
    serialized = {
        "id": "example",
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
    motor_config = HybridMotorConfig(serialized)
    assert motor_config.serialize() == serialized
