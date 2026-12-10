# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
from setuptools import setup

setup(
    name='carrito_ag',
    version='0.1.0',
    packages=['carrito_ag'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/carrito_ag']),
        ('share/carrito_ag', ['package.xml']),
        ('share/carrito_ag/launch', ['launch/ag.launch.py']),
    ],
    install_requires=['setuptools'],
    entry_points={'console_scripts': [
        'ag = carrito_ag.ag:main',
        'lenguaje = carrito_ag.lenguaje:main',
        'vision = carrito_ag.vision:main',
    ]},
)
