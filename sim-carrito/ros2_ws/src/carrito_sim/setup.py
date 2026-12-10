# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
from setuptools import setup

setup(
    name='carrito_sim',
    version='0.1.0',
    packages=['carrito_sim'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/carrito_sim']),
        ('share/carrito_sim', ['package.xml']),
        ('share/carrito_sim/launch', ['launch/sala.launch.py', 'launch/real.launch.py']),
        ('share/carrito_sim/worlds', ['worlds/sala.sdf']),
    ],
    install_requires=['setuptools'],
    entry_points={'console_scripts': [
        'puente = carrito_sim.puente:main',
        'detector = carrito_sim.detector:main',
        'seguidor = carrito_sim.seguidor:main',
        'camara_esp32 = carrito_sim.camara_esp32:main',
    ]},
)
