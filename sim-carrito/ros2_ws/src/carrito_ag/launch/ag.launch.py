# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# AG + los tres pilotos. Cada piloto propone en /ag/propuesta/<estrategia> y solo trabaja si el AG lo elige;
# el AG es el único que publica /car/command. Lo incluyen sala.launch.py y real.launch.py con piloto:=ag.
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    sim_time = {'use_sim_time': LaunchConfiguration('use_sim_time')}
    # 20 s y no 10: la primera consulta carga el modelo (~10 s) y, si vence, Ollama la sigue procesando
    # y encola la siguiente, que también vence (cascada vista el 30-nov con la sim corriendo)
    modelo = {'modelo': LaunchConfiguration('modelo'), 'timeout': 20.0}

    def piloto(paquete, ejecutable, estrategia, extra=()):
        return Node(package=paquete, executable=ejecutable, output='screen',
                    parameters=[sim_time, {'con_ag': True}, *extra],
                    remappings=[('car/command', f'ag/propuesta/{estrategia}')])

    return LaunchDescription([
        DeclareLaunchArgument('modelo', default_value='qwen3-vl:4b-instruct', description='modelo de Ollama'),
        DeclareLaunchArgument('estrategia', default_value='regla', description='regla | vlm | vla por defecto en misiones'),
        DeclareLaunchArgument('use_sim_time', default_value='false'),
        # Subgrafos que el gateway (Apollo, :4000) compone con el del AG: lenguaje (LLM) y visión (VLM)
        Node(package='carrito_ag', executable='lenguaje', output='screen'),
        Node(package='carrito_ag', executable='vision', output='screen', parameters=[sim_time, modelo]),
        Node(package='carrito_ag', executable='ag', output='screen',
             parameters=[sim_time, {'estrategia': LaunchConfiguration('estrategia')}]),
        piloto('carrito_sim', 'seguidor', 'regla'),
        piloto('carrito_vlm', 'hibrido', 'vlm', [modelo]),
        piloto('carrito_vlm', 'piloto', 'vla', [modelo]),
        # Cualquier objeto (misiones 'objeto:<nombre>'): el VLM lo ubica y un tracker lo sigue en /car/objetivo
        Node(package='carrito_vlm', executable='localizador', output='screen', parameters=[sim_time, modelo]),
    ])
