"""Launch TARI with ros2_control and configurable hardware."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import Command, FindExecutable, LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    """Generate the TARI control launch description."""
    package_share = Path(
        get_package_share_directory('tari_description')
    )

    xacro_file = package_share / 'urdf' / 'tari.urdf.xacro'
    controllers_file = package_share / 'config' / 'controllers.yaml'

    hardware_plugin = LaunchConfiguration('hardware_plugin')

    hardware_plugin_arg = DeclareLaunchArgument(
        'hardware_plugin',
        default_value='mock_components/GenericSystem',
        description='Hardware interface plugin used by ros2_control.',
    )

    robot_description = ParameterValue(
        Command([
            FindExecutable(name='xacro'),
            ' ',
            str(xacro_file),
            ' hardware_plugin:=',
            hardware_plugin,
        ]),
        value_type=str,
    )

    robot_state_publisher = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        parameters=[{
            'robot_description': robot_description,
        }],
        output='screen',
    )

    controller_manager = Node(
        package='controller_manager',
        executable='ros2_control_node',
        parameters=[str(controllers_file)],
        output='screen',
    )

    return LaunchDescription([
        hardware_plugin_arg,
        robot_state_publisher,
        controller_manager,
    ])
