# Third-Party Software Notices

TARI uses third-party software components for embedded development, hardware interfaces, and automated testing.

The original TARI source code is distributed under the MIT License. Third-party components remain subject to their respective licenses.

## SparkFun 6DoF LSM6DSV16X

- **Provider:** SparkFun Electronics
- **Purpose:** LSM6DSV16X IMU interface
- **License:** MIT
- **Source:** https://github.com/sparkfun/SparkFun_6DoF_LSM6DSV16X_Arduino_Library

The library is managed as an external dependency through PlatformIO and is not included in this repository.

## STMicroelectronics Sensor Driver

- **Provider:** STMicroelectronics
- **Purpose:** Sensor driver components distributed with the SparkFun library
- **License:** BSD 3-Clause
- **Copyright:** 2019 STMicroelectronics

The driver is distributed as part of the external SparkFun dependency and retains its original licensing terms.

## Unity Test Framework

- **Purpose:** Host-based unit testing
- **License:** MIT
- **Source:** https://github.com/ThrowTheSwitch/Unity

Unity is obtained through the development toolchain and is not included in this repository.

## Development Toolchain

The project uses PlatformIO and the Arduino STM32 framework. These tools and frameworks are distributed separately under their respective licenses.

## License Scope

The repository's MIT License applies to original TARI material for which the project author holds the necessary rights.

Third-party software is not relicensed by TARI. Its original copyright notices and license conditions remain applicable.

## Engineering Console

The [backend](software/engineering_console/backend/pyproject.toml) uses
[FastAPI](https://github.com/fastapi/fastapi) and
[Pydantic](https://github.com/pydantic/pydantic) under MIT terms, and
[Uvicorn](https://github.com/encode/uvicorn) and
[pySerial](https://github.com/pyserial/pyserial) under BSD 3-Clause terms.
See the [Pixi lockfile](software/engineering_console/pixi.lock) for the
resolved Python environment.

The frontend uses [React, React DOM and Scheduler](https://github.com/facebook/react)
under MIT terms. The [npm lockfile](software/engineering_console/frontend/package-lock.json)
also records build and test dependencies, including packages under Apache,
BSD, ISC and Mozilla Public License terms. The checked-in TypeScript schema
is generated from TARI's OpenAPI description using openapi-typescript.

## ROS 2 and commissioning

The [ROS 2 workspace](software/ros2_ws/README.md) uses ROS 2 Jazzy,
RViz, Xacro and ros2_control through RoboStack and conda-forge. The
[workspace lockfile](software/ros2_ws/pixi.lock) identifies the external
packages. Their licenses vary by component. The TARI package manifests
and license files apply to TARI's own code.

The [ODESC utilities](tools/odesc/README.md) use the external
[ODrive Python package](https://pypi.org/project/odrive/) for device access.
Check the license and compatibility of the installed version.

This source distribution excludes installed environments, compiled firmware
and frontend bundles. Before redistributing built artifacts, review the
actual included dependencies and retain required copyright and license
notices, including any applicable source availability requirements.
