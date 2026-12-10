# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import LaunchConfigurationEquals
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PythonExpression
from launch_ros.actions import Node


def generate_launch_description():
    mundo = os.path.join(get_package_share_directory('carrito_sim'), 'worlds', 'sala.sdf')
    sim = {'use_sim_time': True}
    return LaunchDescription([
        DeclareLaunchArgument('piloto', default_value='ag',
                              description='ag | regla | vlm | hibrido | ninguno (ag = el agente elige; los demás, un piloto suelto para evaluar) (ninguno = manejo a mano con /car/command)'),
        DeclareLaunchArgument('modelo', default_value='qwen3-vl:4b-instruct', description='modelo de Ollama'),
        DeclareLaunchArgument('gui', default_value='true', description='false = solo el servidor (evaluaciones)'),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(
                get_package_share_directory('ros_gz_sim'), 'launch', 'gz_sim.launch.py')),
            launch_arguments={'gz_args': PythonExpression(
                ["'-r ' + ('' if '", LaunchConfiguration('gui'), f"' == 'true' else '-s ') + '{mundo}'"])}.items()),
        Node(package='ros_gz_bridge', executable='parameter_bridge', parameters=[sim], arguments=[
            '/cmd_vel@geometry_msgs/msg/Twist]ignition.msgs.Twist',
            '/car/image_raw@sensor_msgs/msg/Image[ignition.msgs.Image',
            '/ultrasonido/scan@sensor_msgs/msg/LaserScan[ignition.msgs.LaserScan',
            '/clock@rosgraph_msgs/msg/Clock[ignition.msgs.Clock',
            '/world/sala/pose/info@tf2_msgs/msg/TFMessage[ignition.msgs.Pose_V',
        ], remappings=[('/world/sala/pose/info', '/pose_info')]),
        Node(package='carrito_sim', executable='puente', parameters=[sim], output='screen'),
        Node(package='carrito_sim', executable='detector', parameters=[sim], output='screen'),
        Node(package='carrito_sim', executable='seguidor', parameters=[sim], output='screen',
             condition=LaunchConfigurationEquals('piloto', 'regla')),
        Node(package='carrito_vlm', executable='piloto', output='screen',
             parameters=[{'modelo': LaunchConfiguration('modelo')}],
             condition=LaunchConfigurationEquals('piloto', 'vlm')),
        Node(package='carrito_vlm', executable='hibrido', output='screen',
             parameters=[{'modelo': LaunchConfiguration('modelo')}],
             condition=LaunchConfigurationEquals('piloto', 'hibrido')),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(
                get_package_share_directory('carrito_ag'), 'launch', 'ag.launch.py')),
            launch_arguments={'modelo': LaunchConfiguration('modelo'), 'use_sim_time': 'true'}.items(),
            condition=LaunchConfigurationEquals('piloto', 'ag')),
    ])
