# Carrito real: la cámara por HTTP y la distancia por micro-ROS reemplazan a Gazebo y puente.py.
# El micro-ros-agent corre aparte (servicio "agente" del compose).
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import LaunchConfigurationEquals
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('piloto', default_value='ninguno',
                              description='regla | vlm | hibrido | ninguno (ninguno = manejo a mano con /car/command)'),
        DeclareLaunchArgument('modelo', default_value='qwen3-vl:4b-instruct', description='modelo de Ollama'),
        DeclareLaunchArgument('url', default_value='http://10.67.6.252/capture', description='GET /capture del ESP32'),
        Node(package='carrito_sim', executable='camara_esp32', output='screen',
             parameters=[{'url': LaunchConfiguration('url')}]),
        Node(package='carrito_sim', executable='detector', output='screen'),
        Node(package='carrito_sim', executable='seguidor', output='screen',
             condition=LaunchConfigurationEquals('piloto', 'regla')),
        Node(package='carrito_vlm', executable='piloto', output='screen',
             parameters=[{'modelo': LaunchConfiguration('modelo')}],
             condition=LaunchConfigurationEquals('piloto', 'vlm')),
        Node(package='carrito_vlm', executable='hibrido', output='screen',
             parameters=[{'modelo': LaunchConfiguration('modelo')}],
             condition=LaunchConfigurationEquals('piloto', 'hibrido')),
    ])
