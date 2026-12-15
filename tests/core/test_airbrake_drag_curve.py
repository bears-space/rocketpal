# Copyright (C) 2023-2026  BEARS e.V. and contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from rocketpy import AirBrakes, Function

from rocketpal.core.flight_simulation import _make_airbrake_drag_curve_function


def test_airbrake_curve_callable_preserves_explicit_interpolation():
    curve = Function(
        [[0, 0, 0], [0, 1, 0], [1, 0, 0], [1, 1, 1]],
        inputs=["Deployment Level", "Mach"],
        outputs="Drag Coefficient",
        interpolation="linear",
    )
    airbrakes = AirBrakes(
        drag_coefficient_curve=_make_airbrake_drag_curve_function(curve),
        reference_area=1,
    )

    assert airbrakes.drag_coefficient(0.2, 0.2) == pytest.approx(0.2)
