# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Carrito real: la cámara por HTTP y la distancia por micro-ROS reemplazan a Gazebo y puente.py.
# El micro-ros-agent corre aparte (servicio "agente" del compose).
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import LaunchConfigurationEquals
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('piloto', default_value='ag',
                              description='ag | regla | vlm | hibrido | ninguno (ag = el agente elige) (ninguno = manejo a mano con /car/command)'),
        DeclareLaunchArgument('modelo', default_value='qwen3-vl:4b-instruct', description='modelo de Ollama'),
        DeclareLaunchArgument('url', default_value='http://10.67.6.252/capture', description='GET /capture del ESP32 (el stream se toma del puerto 81 de la misma IP)'),
        DeclareLaunchArgument('clahe', default_value='false', description='true = CLAHE en la luminosidad (más contraste con poca luz)'),
        DeclareLaunchArgument('camara', default_value='stream', description='stream (MJPEG :81) | capture (una foto por pedido)'),
        Node(package='carrito_sim', executable='camara_esp32', output='screen',
             parameters=[{'url': LaunchConfiguration('url'), 'modo': LaunchConfiguration('camara'),
                          'clahe': LaunchConfiguration('clahe')}]),
        Node(package='carrito_sim', executable='detector', output='screen'),
        Node(package='carrito_sim', executable='seguidor', output='screen',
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
            launch_arguments={'modelo': LaunchConfiguration('modelo'), 'use_sim_time': 'false'}.items(),
            condition=LaunchConfigurationEquals('piloto', 'ag')),
    ])
