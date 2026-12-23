"""Launch TARI robot description and visualization tools."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.substitutions import Command, FindExecutable
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    """Generate the robot visualization launch description."""
    package_share = Path(
        get_package_share_directory('tari_description')
    )

    xacro_file = package_share / 'urdf' / 'tari.urdf.xacro'
    rviz_config = package_share / 'rviz' / 'tari.rviz'

    robot_description = ParameterValue(
        Command([
            FindExecutable(name='xacro'),
            ' ',
            str(xacro_file),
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

    joint_state_publisher_gui = Node(
        package='joint_state_publisher_gui',
        executable='joint_state_publisher_gui',
        output='screen',
    )

    rviz = Node(
        package='rviz2',
        executable='rviz2',
        arguments=['-d', str(rviz_config)],
        output='screen',
    )

    return LaunchDescription([
        robot_state_publisher,
        joint_state_publisher_gui,
        rviz,
    ])
