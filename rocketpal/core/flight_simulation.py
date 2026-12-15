# Copyright (C) 2023-2026  BEARS e.V. and contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import math
import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path

from rocketpy import (
    AirBrakes,
    Environment,
    Flight,
    Function,
    MonteCarlo,
    Rocket,
)
from rocketpy.motors import (
    CylindricalTank,
    Fluid,
    GenericMotor,
    HybridMotor,
    LiquidMotor,
    MassFlowRateBasedTank,
    SolidMotor,
)
from rocketpy.simulation.flight_data_exporter import FlightDataExporter
from rocketpy.stochastic import (
    StochasticAirBrakes,
    StochasticEnvironment,
    StochasticFlight,
    StochasticGenericMotor,
    StochasticParachute,
    StochasticRocket,
    StochasticSolidMotor,
)

from rocketpal.core.part import Part
from rocketpal.exporters.airbrake_export import (
    plot_airbrake_deployment_over_time,
)
from rocketpal.exporters.altitude_plots import plot_altitude_over_time
from rocketpal.exporters.flight_data_export import (
    export_flight_data_to_csv,
    export_flight_data_to_csv_in_simulated_sensor_module_format,
)
from rocketpal.hacks.matplotlib_hacks import (
    hack_override_matplotlib_show,
    hack_override_matplotlib_show_reset,
)
from rocketpal.parsers.airbrake_config import AirbrakeConfig
from rocketpal.parsers.fins_config import FinsConfig
from rocketpal.parsers.location_config import LocationConfig
from rocketpal.parsers.motor_config import MotorConfig, MotorType
from rocketpal.parsers.nosecone_config import NoseconeConfig
from rocketpal.parsers.parachute_config import ParachuteConfig
from rocketpal.parsers.rail_button_config import RailButtonConfig
from rocketpal.parsers.simulation_config import SimulationConfig
from rocketpal.parsers.weather_config import WeatherConfig
from rocketpal.utilities.config_calc import calculate_center_of_mass

logger = logging.getLogger(__name__)


def _make_airbrake_drag_curve_function(
    drag_curve: Function,
) -> Callable[[float, float], float]:
    def drag_coefficient(deployment_level: float, mach: float) -> float:
        return drag_curve(deployment_level, mach)  # type: ignore

    return drag_coefficient


def wind_speed_and_direction_to_east_and_north(
    wind_speed: float, wind_direction: float
) -> tuple[float, float]:
    """Converts meteorological wind speed and direction to east/north components.

    Meteorological convention uses directions from 0°=North clockwise. Wind FROM
    direction theta blows toward the opposite. Convert to Cartesian coordinates
    where velocity vector points toward angle = theta + 180°.

    Parameters
    ----------
    wind_speed : float
        The wind speed in m/s.
    wind_direction : float
        The wind direction in degrees (meteorological convention: FROM this direction).

    Returns
    -------
    tuple[float, float]
        The east and north components of the wind velocity vector.
    """
    wind_direction_rad = math.radians(wind_direction)
    east_component = -math.sin(wind_direction_rad)
    north_component = -math.cos(wind_direction_rad)
    return (east_component * wind_speed, north_component * wind_speed)


class FlightSimulation:
    def __init__(
        self,
        config: SimulationConfig,
        output_folder: Path,
        thrust_curve_file_path: Path,
        motor_config: MotorConfig,
        parachutes: list[ParachuteConfig],
        airbrakes: list[AirbrakeConfig],
        rail_button_config: RailButtonConfig,
        nosecone_config: NoseconeConfig,
        power_off_drag_curve_file_path: Path,
        power_on_drag_curve_file_path: Path,
        fins_config: FinsConfig,
        launch_location: LocationConfig,
        weather_config: WeatherConfig,
    ) -> None:
        # Store configs / folders
        self.config: SimulationConfig = config
        self.output_folder: Path = output_folder

        # Define some variable types
        self.flight: Flight

        # Setup environment
        self.environment: Environment = Environment(
            latitude=launch_location.latitude,  # type: ignore
            longitude=launch_location.longitude,  # type: ignore
            elevation=launch_location.elevation,  # type: ignore
        )
        self.environment.set_date(config.launch_date)
        self.stochastic_environment: StochasticEnvironment
        if config.use_weather_forecast_instead_of_config:  # type: ignore
            self.environment.set_atmospheric_model(type="Forecast", file="GFS")
            if config.enable_monte_carlo_simulation:  # type: ignore
                logger.error(
                    "FlightSimulation: MonteCarlo simulation is not supported when using weather forecasts! Quitting..."
                )
                sys.exit(1)
            # self.environment.set_atmospheric_model(type="Ensemble", file="GEFS")
            # self.environment.select_ensemble_member(3)
            # self.stochastic_environment = StochasticEnvironment(
            #    environment=self.environment,
            #    ensemble_member=range(0, self.environment.num_ensemble_members)
            # )
        else:
            (wind_east, wind_north) = wind_speed_and_direction_to_east_and_north(
                weather_config.wind_speed_in_m_per_s,  # type: ignore
                weather_config.wind_direction_in_degrees,  # type: ignore
            )
            self.environment.set_atmospheric_model(
                type="custom_atmosphere",
                pressure=None,
                temperature=None,
                wind_u=[(0, wind_east)],  # type: ignore
                wind_v=[(0, wind_north)],  # type: ignore
            )
            if config.enable_monte_carlo_simulation:  # type: ignore
                self.stochastic_environment = StochasticEnvironment(
                    environment=self.environment,
                    wind_velocity_x_factor=(
                        1.0,
                        weather_config.wind_x_y_factor_standard_deviation,  # type: ignore
                    ),
                    wind_velocity_y_factor=(
                        1.0,
                        weather_config.wind_x_y_factor_standard_deviation,  # type: ignore
                    ),
                )

        # Setup motor
        self.motor: GenericMotor
        self.stochastic_motor: StochasticGenericMotor
        match motor_config.motor_type:  # type: ignore
            case MotorType.SOLID:
                self.motor = SolidMotor(
                    thrust_source=str(thrust_curve_file_path),
                    dry_mass=motor_config.dry_mass,  # type: ignore
                    dry_inertia=motor_config.dry_inertia,  # type: ignore
                    nozzle_radius=motor_config.nozzle_radius,  # type: ignore
                    grain_number=motor_config.grain_number,  # type: ignore
                    grain_density=motor_config.grain_density,  # type: ignore
                    grain_outer_radius=motor_config.grain_outer_radius,  # type: ignore
                    grain_initial_inner_radius=motor_config.grain_initial_inner_radius,  # type: ignore
                    grain_initial_height=motor_config.grain_initial_height,  # type: ignore
                    grain_separation=motor_config.grain_separation,  # type: ignore
                    grains_center_of_mass_position=motor_config.grains_center_of_mass_position,  # type: ignore
                    center_of_dry_mass_position=motor_config.center_of_dry_mass_position,  # type: ignore
                    nozzle_position=motor_config.nozzle_position,  # type: ignore
                    burn_time=motor_config.burn_time,  # type: ignore
                    throat_radius=motor_config.throat_radius,  # type: ignore
                    coordinate_system_orientation="nozzle_to_combustion_chamber",
                )
                if config.enable_monte_carlo_simulation:  # type: ignore
                    self.stochastic_motor = StochasticSolidMotor(
                        solid_motor=self.motor,
                        total_impulse=motor_config.total_impulse_standard_deviation_factor  # type: ignore
                        * self.motor.total_impulse,
                    )
            case MotorType.HYBRID:
                # Define the fluids
                oxidizer_liquid = Fluid(
                    name="oxidizer_l",
                    density=motor_config.oxidizer_liquid_density,  # type: ignore
                )
                oxidizer_gas = Fluid(
                    name="oxidizer_g",
                    density=motor_config.oxidizer_gas_density,  # type: ignore
                )

                # Define tank geometry
                tank_shape = CylindricalTank(
                    motor_config.oxidizer_tank_radius,  # type: ignore
                    motor_config.oxidizer_tank_height,  # type: ignore
                )

                oxidizer_tank = MassFlowRateBasedTank(
                    name="oxidizer_tank",
                    geometry=tank_shape,
                    flux_time=motor_config.oxidizer_flux_time,  # type: ignore
                    initial_liquid_mass=motor_config.oxidizer_liquid_mass,  # type: ignore
                    initial_gas_mass=motor_config.oxidizer_gas_mass,  # type: ignore
                    liquid_mass_flow_rate_in=0,
                    liquid_mass_flow_rate_out=motor_config.oxidizer_liquid_mass_flow_rate,  # type: ignore
                    gas_mass_flow_rate_in=0,
                    gas_mass_flow_rate_out=motor_config.oxidizer_gas_mass_flow_rate,  # type: ignore
                    liquid=oxidizer_liquid,
                    gas=oxidizer_gas,
                )
                self.motor = HybridMotor(
                    thrust_source=str(thrust_curve_file_path),
                    dry_mass=motor_config.dry_mass,  # type: ignore
                    dry_inertia=motor_config.dry_inertia,  # type: ignore
                    nozzle_radius=motor_config.nozzle_radius,  # type: ignore
                    grain_number=motor_config.grain_number,  # type: ignore
                    grain_density=motor_config.grain_density,  # type: ignore
                    grain_outer_radius=motor_config.grain_outer_radius,  # type: ignore
                    grain_initial_inner_radius=motor_config.grain_initial_inner_radius,  # type: ignore
                    grain_initial_height=motor_config.grain_initial_height,  # type: ignore
                    grain_separation=motor_config.grain_separation,  # type: ignore
                    grains_center_of_mass_position=motor_config.grains_center_of_mass_position,  # type: ignore
                    center_of_dry_mass_position=motor_config.center_of_dry_mass_position,  # type: ignore
                    burn_time=motor_config.burn_time,  # type: ignore
                    throat_radius=motor_config.throat_radius,  # type: ignore
                    coordinate_system_orientation="nozzle_to_combustion_chamber",
                )
                self.motor.add_tank(  # type: ignore
                    tank=oxidizer_tank,
                    position=motor_config.oxidizer_tank_position,  # type: ignore
                )

                if config.enable_monte_carlo_simulation:  # type: ignore
                    # TODO if RocketPy introduces a StochasticHybridMotor class, implement this
                    logger.error(
                        "FlightSimulation: Monte Carlo simulation not supported for Hybrid motors! Quitting..."
                    )
                    sys.exit(1)

            case _:
                raise ValueError(f"Unsupported motor type {motor_config.motor_type}!")  # type: ignore

        # Create rocket
        rocket_mass_without_motor: float
        center_of_mass_without_motor: float
        rocket_mass_without_motor = (
            config.mass_without_motor_in_g / 1000.0  # type: ignore
        )
        center_of_mass_without_motor = (
            config.center_of_mass_in_m  # type: ignore
        )
        logger.info(
            f"FlightSimulation: configured to use mass_without_motor={rocket_mass_without_motor}kg and center_of_mass_without_motor={center_of_mass_without_motor}m"
        )
        logger.info(
            f"FlightSimulation: rocket mass (without motor) is {rocket_mass_without_motor}kg"
        )
        logger.info(
            f"FlightSimulation: rocket mass (without motor + motor drymass) is {rocket_mass_without_motor + motor_config.dry_mass}kg"  # type: ignore
        )
        logger.info(
            f"FlightSimulation: rocket mass (without motor + motor drymass + motor propmass) is {rocket_mass_without_motor + motor_config.dry_mass + motor_config.prop_mass}kg"  # type: ignore
        )
        self.rocket: Rocket = Rocket(
            radius=config.diameter_in_m / 2.0,  # type: ignore
            mass=rocket_mass_without_motor,
            inertia=(
                self.config.inertia_11,  # type: ignore
                self.config.inertia_22,  # type: ignore
                self.config.inertia_33,  # type: ignore
            ),
            power_off_drag=str(power_off_drag_curve_file_path),
            power_on_drag=str(power_on_drag_curve_file_path),
            center_of_mass_without_motor=center_of_mass_without_motor,
            coordinate_system_orientation="tail_to_nose",
        )
        if config.enable_monte_carlo_simulation:  # type: ignore
            self.stochastic_rocket: StochasticRocket = StochasticRocket(
                rocket=self.rocket,
                mass=self.config.mass_standard_deviation_factor  # type: ignore
                * rocket_mass_without_motor,
                center_of_mass_without_motor=self.config.center_of_mass_standard_deviation_factor  # type: ignore
                * center_of_mass_without_motor,
                inertia_11=self.config.inertia_standard_deviation_factor  # type: ignore
                * self.config.inertia_11,  # type: ignore
                inertia_22=self.config.inertia_standard_deviation_factor  # type: ignore
                * self.config.inertia_22,  # type: ignore
                inertia_33=self.config.inertia_standard_deviation_factor  # type: ignore
                * self.config.inertia_33,  # type: ignore
                power_off_drag_factor=(
                    1.0,
                    self.config.power_off_drag_factor_standard_deviation,  # type: ignore
                ),
                power_on_drag_factor=(
                    1.0,
                    self.config.power_on_drag_factor_standard_deviation,  # type: ignore
                ),
            )
        logger.info(
            f"FlightSimulation: ROCKET COM WITHOUT MOTOR is {(0.0, 0.0, float(center_of_mass_without_motor))}"
        )
        motor_part: Part
        match motor_config.motor_type:  # type: ignore
            case MotorType.SOLID:
                motor_part = Part(
                    name="motor",
                    mass=motor_config.dry_mass + motor_config.prop_mass,  # type: ignore
                    center_of_mass=self.config.motor_position  # type: ignore
                    + motor_config.center_of_dry_mass_position,  # type: ignore
                )
            case MotorType.HYBRID:
                # TODO create virtual part of hybrid motor for center of mass calculation
                logger.warning(
                    "FlightSimulation: TODO rocket center of mass calculation doesn't consider oxidizer COM yet! (missing implementation)"
                )
                motor_part = Part(
                    name="motor",
                    mass=motor_config.dry_mass  # type: ignore
                    + motor_config.prop_mass  # type: ignore
                    + motor_config.oxidizer_liquid_mass  # type: ignore
                    + motor_config.oxidizer_gas_mass,  # type: ignore
                    center_of_mass=self.config.motor_position  # type: ignore
                    + motor_config.center_of_dry_mass_position,  # type: ignore
                )
            case _:
                raise ValueError(f"Unsupported motor type {motor_config.motor_type}!")  # type: ignore

        center_of_mass = tuple(
            float(component)
            for component in calculate_center_of_mass(
                parts=[
                    Part(
                        name="rocket_without_motor",
                        mass=rocket_mass_without_motor,
                        center_of_mass=center_of_mass_without_motor,
                    ),
                    motor_part,
                ]
            )
        )
        logger.info(f"FlightSimulation: ROCKET COM WITH MOTOR is {center_of_mass}")

        # Add motor to rocket
        self.rocket.add_motor(self.motor, position=self.config.motor_position)  # type: ignore
        if config.enable_monte_carlo_simulation:  # type: ignore
            self.stochastic_rocket.add_motor(self.stochastic_motor)

        # Add rail guides
        self.rocket.set_rail_buttons(
            upper_button_position=rail_button_config.upper_button_position,  # type: ignore
            lower_button_position=rail_button_config.lower_button_position,  # type: ignore
            angular_position=rail_button_config.angular_position,  # type: ignore
        )

        # Add aerodynamic components
        nosecone_length = nosecone_config.length  # type: ignore
        nosecone_tip_upper_limit_position = (
            nosecone_config.position + nosecone_length  # type: ignore
        )
        logger.info(
            f"FlightSimulation: Configured nosecone with length={nosecone_length}m, upper_position_limit={nosecone_tip_upper_limit_position}m based on parts list"
        )
        self.rocket.add_nose(
            length=nosecone_length,
            kind=nosecone_config.kind,  # type: ignore
            position=nosecone_tip_upper_limit_position,
            bluffness=nosecone_config.bluffness,  # type: ignore
            power=nosecone_config.power_if_using_powerseries_kind,
            base_radius=nosecone_config.base_radius,
        )
        self.rocket.add_trapezoidal_fins(
            n=fins_config.n,  # type: ignore
            root_chord=fins_config.root_chord,  # type: ignore
            tip_chord=fins_config.tip_chord,  # type: ignore
            span=fins_config.span,  # type: ignore
            position=fins_config.position,  # type: ignore
            cant_angle=fins_config.cant_angle,  # type: ignore
            sweep_length=fins_config.sweep_length,
            sweep_angle=fins_config.sweep_angle,
            radius=fins_config.radius,
        )

        # Add parachutes
        self.stochastic_parachutes: list[StochasticParachute] = []
        for parachute in parachutes:
            parachute_object = self.rocket.add_parachute(
                name=parachute.id,  # type: ignore
                cd_s=parachute.drag_coefficient_times_reference_area,  # type: ignore
                trigger=parachute.ejection_altitude,
                sampling_rate=parachute.ejection_sampling_rate_hertz,  # type: ignore
                lag=parachute.opening_lag_seconds,  # type: ignore
                noise=(
                    parachute.noise_mean_pascal,  # type: ignore
                    parachute.noise_standard_deviation_pascal,  # type: ignore
                    parachute.noise_time_correlation_pascal,  # type: ignore
                ),
            )
            if config.enable_monte_carlo_simulation:  # type: ignore
                stochastic_parachute = StochasticParachute(
                    parachute=parachute_object,
                    cd_s=parachute.drag_coefficient_times_reference_area_standard_deviation_factor  # type: ignore
                    * parachute.drag_coefficient_times_reference_area,  # type: ignore
                    lag=parachute.opening_lag_seconds_standard_deviation_factor  # type: ignore
                    * parachute.opening_lag_seconds,  # type: ignore
                )
                self.stochastic_parachutes.append(stochastic_parachute)
                self.stochastic_rocket.add_parachute(stochastic_parachute)

        # Add airbrakes
        self.airbrake_objects: list[AirBrakes] = []
        self.stochastic_airbrakes: list[StochasticAirBrakes] = []
        self.airbrake_mach_maxima: list[float] = []
        for airbrake in airbrakes:
            # Create an airbrake controller function where the environment is pre-filled
            airbrake_controller_function = partial(
                airbrake.controller_function,
                self.environment,
                self.rocket,
            )
            drag_curve = Function(
                str(airbrake.drag_curve_filepath),
                inputs=["Deployment Level", "Mach"],
                outputs="Drag Coefficient",
                interpolation="rbf",
            )
            self.airbrake_mach_maxima.append(float(drag_curve.y_array.max()))

            # Actually add the controller function
            airbrake_object, controller = self.rocket.add_air_brakes(
                drag_coefficient_curve=_make_airbrake_drag_curve_function(drag_curve),
                controller_function=airbrake_controller_function,
                sampling_rate=airbrake.sampling_rate_hz,  # type: ignore
                clamp=True,
                name=airbrake.id,  # type: ignore
                return_controller=True,
            )  # type: ignore
            self.airbrake_objects.append(airbrake_object)
            if config.enable_monte_carlo_simulation:  # type: ignore
                stochastic_airbrake = StochasticAirBrakes(
                    air_brakes=airbrake_object,
                    drag_coefficient_curve_factor=(
                        1.0,
                        airbrake.drag_curve_standard_deviation_factor,  # type: ignore
                    ),
                )
                self.stochastic_airbrakes.append(stochastic_airbrake)
                self.stochastic_rocket.add_air_brakes(stochastic_airbrake, controller)

        logger.info(
            f"FlightSimulation: calculated rocket mass (rocket.evaluate_dry_mass) is {self.rocket.evaluate_dry_mass()}kg"
        )

        # Print uncertainties of the stochastic classes
        if config.enable_monte_carlo_simulation:  # type: ignore
            self.stochastic_environment.visualize_attributes()
            self.stochastic_motor.visualize_attributes()
            self.stochastic_rocket.visualize_attributes()
            for stochastic_parachute in self.stochastic_parachutes:
                stochastic_parachute.visualize_attributes()
            for stochastic_airbrake in self.stochastic_airbrakes:
                stochastic_airbrake.visualize_attributes()

    def simulate(self) -> None:
        """
        Simulates the flight of the rocket.
        """
        # Run the simulation
        self.flight = Flight(
            rocket=self.rocket,
            environment=self.environment,
            rail_length=self.config.rail_length_in_m,  # type: ignore
            inclination=self.config.inclination,  # type: ignore
            heading=self.config.heading,  # type: ignore
        )

        # Run the monte carlo (stochastic) simulation
        if self.config.enable_monte_carlo_simulation:  # type: ignore
            self.stochastic_flight: StochasticFlight = StochasticFlight(
                flight=self.flight,
                inclination=self.config.inclination_standard_deviation_degrees,  # type: ignore
                heading=self.config.heading_standard_deviation_degrees,  # type: ignore
            )
            self.stochastic_flight.visualize_attributes()

            # ensure subfolder exists
            (self.output_folder / "monte_carlo_analysis").mkdir(
                parents=True, exist_ok=True
            )
            self.monte_carlo_simulation = MonteCarlo(
                filename=str(
                    self.output_folder / "monte_carlo_analysis" / "monte_carlo_class"
                ),
                environment=self.stochastic_environment,
                rocket=self.stochastic_rocket,
                flight=self.stochastic_flight,
            )
            self.monte_carlo_simulation.simulate(
                number_of_simulations=self.config.number_of_simulations,  # type: ignore
                append=False,
                include_function_data=False,
                parallel=self.config.parallel,  # type: ignore
            )
        else:
            logger.info(
                "FlightSimulation: Monte Carlo simulation is disabled, skipping ..."
            )

    def show_input_info(self) -> None:
        """
        Outputs information and plots about the input parameters of the simulation, including environment, motor, and rocket details.
        """
        assert self.environment is not None
        assert self.motor is not None
        assert self.rocket is not None

        plots_dir = self.output_folder / "plots"
        rocket_plots_dir = plots_dir / "rocket"
        plots_dir.mkdir(parents=True, exist_ok=True)
        rocket_plots_dir.mkdir(parents=True, exist_ok=True)

        # Print environment info
        print("ENVIRONMENT INFO START")
        self.environment.prints.all()
        self.environment.plots.info(
            filename=str(self.output_folder / "plots" / "environment.png")
        )
        print("ENVIRONMENT INFO END")

        # Print motor info
        print("MOTOR INFO START")
        self.motor.prints.all()
        self.motor.plots.thrust(
            filename=str(self.output_folder / "plots" / "rocket" / "motor_thrust.png")
        )
        self.motor.plots.mass_flow_rate(
            filename=str(
                self.output_folder / "plots" / "rocket" / "motor_mass_flow_rate.png"
            )
        )
        self.motor.plots.exhaust_velocity(
            filename=str(
                self.output_folder / "plots" / "rocket" / "motor_exhaust_velocity.png"
            )
        )
        self.motor.plots.total_mass(
            filename=str(
                self.output_folder / "plots" / "rocket" / "motor_total_mass.png"
            )
        )
        self.motor.plots.propellant_mass(
            filename=str(
                self.output_folder / "plots" / "rocket" / "motor_propellant_mass.png"
            )
        )
        self.motor.plots.center_of_mass(
            filename=str(
                self.output_folder / "plots" / "rocket" / "motor_center_of_mass.png"
            )
        )
        self.motor.plots.inertia_tensor(
            filename=str(
                self.output_folder / "plots" / "rocket" / "motor_inertia_tensor.png"
            )
        )
        print("MOTOR INFO END")

        # Show graphics about the rocket
        self.rocket.plots.static_margin(
            filename=str(self.output_folder / "plots" / "rocket" / "static_margin.png")
        )
        self.rocket.thrust_to_weight.plot(
            lower=0,
            upper=self.rocket.motor.burn_out_time,
            filename=str(
                self.output_folder / "plots" / "rocket" / "thrust_to_weight.png"
            ),
        )
        self.rocket.plots.drag_curves(
            filename=str(self.output_folder / "plots" / "rocket" / "drag_curves.png")
        )
        self.rocket.draw(
            filename=str(self.output_folder / "plots" / "rocket" / "rocket.png")
        )

        # Show graphics about the airbrakes
        for airbrake, max_mach in zip(self.airbrake_objects, self.airbrake_mach_maxima):
            airbrake.drag_coefficient.plot_2d(
                lower=[0.0, 0.0],
                upper=[1.0, max_mach],
                filename=str(
                    self.output_folder
                    / "plots"
                    / "rocket"
                    / f"airbrake_{airbrake.name}_drag_coefficient_curve.png"
                ),
            )

    def show_results(self) -> None:
        """
        Outputs information and plots about the results of the simulation, including flight data, trajectory, and other relevant metrics.
        """
        assert self.flight is not None

        results_dir = self.output_folder / "plots" / "results"
        parachutes_dir = results_dir / "parachutes"
        results_dir.mkdir(parents=True, exist_ok=True)
        parachutes_dir.mkdir(parents=True, exist_ok=True)

        # Print simulation results
        print("TRADITIONAL RESULTS INFO START")
        self.flight.prints.all()
        print("TRADITIONAL RESULTS INFO END")

        # Show simulation results graphics
        print("TRADITIONAL RESULTS GRAPHICS START")
        self.flight.plots.trajectory_3d(
            filename=str(self.output_folder / "plots" / "results" / "trajectory_3d.png")
        )
        self.flight.plots.linear_kinematics_data(
            filename=str(
                self.output_folder / "plots" / "results" / "linear_kinematics.png"
            )
        )
        self.flight.plots.flight_path_angle_data(
            filename=str(
                self.output_folder / "plots" / "results" / "flight_path_angle_data.png"
            )
        )
        self.flight.plots.attitude_data(
            filename=str(self.output_folder / "plots" / "results" / "attitude_data.png")
        )
        self.flight.plots.angular_kinematics_data(
            filename=str(
                self.output_folder / "plots" / "results" / "angular_kinematics_data.png"
            )
        )
        self.flight.plots.aerodynamic_forces(
            filename=str(
                self.output_folder / "plots" / "results" / "aerodynamic_forces.png"
            )
        )
        self.flight.plots.rail_buttons_forces(
            filename=str(
                self.output_folder / "plots" / "results" / "rail_button_forces.png"
            )
        )
        self.flight.plots.energy_data(
            filename=str(self.output_folder / "plots" / "results" / "energy_data.png")
        )
        self.flight.plots.fluid_mechanics_data(
            filename=str(
                self.output_folder / "plots" / "results" / "fluid_mechanics_data.png"
            )
        )
        self.flight.plots.stability_and_control_data(
            filename=str(
                self.output_folder
                / "plots"
                / "results"
                / "stability_and_control_data.png"
            )
        )
        self.flight.plots.pressure_rocket_altitude(
            filename=str(
                self.output_folder
                / "plots"
                / "results"
                / "pressure_rocket_altitude.png"
            )
        )
        self.flight.plots.center_of_pressure(
            filename=str(
                self.output_folder / "plots" / "results" / "center_of_pressure.png"
            )
        )
        for parachute in self.flight.rocket.parachutes:
            assert parachute.name is not None and parachute.name != ""
            folder = parachutes_dir / parachute.name
            folder.mkdir(parents=True, exist_ok=True)
            parachute.noise_signal_function(
                filename=str(folder / "noise_signal_function.png")
            )
            parachute.noisy_pressure_signal_function(
                filename=str(folder / "noisy_pressure_signal_function.png")
            )
            parachute.clean_pressure_signal_function(
                filename=str(folder / "clean_pressure_signal_function.png")
            )
        if len(self.config.airbrake_ids) > 0:  # type: ignore
            plot_airbrake_deployment_over_time(
                self.flight,
                filepath=self.output_folder
                / "plots"
                / "results"
                / "airbrake_deployment.png",
            )
        plot_altitude_over_time(
            self.flight,
            self.environment,
            filepath=self.output_folder
            / "plots"
            / "results"
            / "altitude_over_time.png",
        )
        print("TRADITIONAL RESULTS GRAPHICS END")

        if self.config.enable_monte_carlo_simulation:  # type: ignore
            print("MONTECARLO RESULTS START")
            print(f"number of loaded sims: {self.monte_carlo_simulation}")
            self.monte_carlo_simulation.prints.all()
            self.monte_carlo_simulation.plots.ellipses(save=True)
            hack_override_matplotlib_show(
                filename=str(
                    self.output_folder / "monte_carlo_analysis" / "histogram.png"
                )
            )
            self.monte_carlo_simulation.plots.all()
            hack_override_matplotlib_show_reset()
            print("MONTECARLO RESULTS END")

    def export_results(self) -> None:
        """Exports the results of the simulation to CSV and KML files for further analysis and visualization."""
        assert self.flight is not None

        # Before export, ensure output folder exists
        self.output_folder.mkdir(parents=True, exist_ok=True)

        # Export raw flight data
        flight_data_exporter = FlightDataExporter(self.flight)
        flight_data_exporter.export_data(
            str(self.output_folder / "raw_flight_data.csv")
        )

        # Export flight data to csv
        export_flight_data_to_csv(
            self.flight,
            self.output_folder / "custom_flight_data.csv",
            self.config.export_flight_data_time_step_seconds,  # type: ignore
        )

        # Export simulated sensor module data to csv
        export_flight_data_to_csv_in_simulated_sensor_module_format(
            self.flight,
            self.output_folder / "simulated_sensor_module_data.csv",
            self.environment,
            self.config.export_flight_data_time_step_seconds,  # type: ignore
        )

        # Export trajectory for Google Earth visulization
        flight_data_exporter.export_kml(
            file_name=str(self.output_folder / "trajectory.kml"),
            extrude=True,
            altitude_mode="relative_to_ground",
        )

        # Export monte carlo ellipses for Google Earth visualization
        if self.config.enable_monte_carlo_simulation:  # type: ignore
            self.monte_carlo_simulation.export_ellipses_to_kml(
                filename=str(
                    self.output_folder
                    / "monte_carlo_analysis"
                    / "monte_carlo_ellipses.kml"
                ),
                origin_lat=self.environment.latitude,
                origin_lon=self.environment.longitude,
            )

        # Export more random stuff needed for Altimax calibration
        with open(self.output_folder / "altimax-calibration-data.txt", "w") as file:
            # Apogee time
            buffer = f"apogee_time: {self.flight.apogee_time}\n"

            # Find time to 400m and 300m descent
            found_400m = False
            for t in range(int(self.flight.apogee_time), int(self.flight.t_final)):  # type: ignore
                if not found_400m:
                    if self.flight.altitude(t) < 400:  # type: ignore
                        buffer += f"time_to_400m_descent: {t}\n"
                        found_400m = True
                elif self.flight.altitude(t) < 300:  # type: ignore
                    buffer += f"time_to_300m_descent: {t}\n"
                    break

            file.write(buffer)
