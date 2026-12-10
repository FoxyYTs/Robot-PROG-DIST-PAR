# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
from setuptools import setup

setup(
    name='carrito_vlm',
    version='0.1.0',
    packages=['carrito_vlm'],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/carrito_vlm']),
        ('share/carrito_vlm', ['package.xml']),
    ],
    install_requires=['setuptools'],
    entry_points={'console_scripts': [
        'piloto = carrito_vlm.piloto:main',
        'hibrido = carrito_vlm.hibrido:main',
        'evaluar = carrito_vlm.evaluar:main',
        'benchmark = carrito_vlm.benchmark:main',
        'localizador = carrito_vlm.localizador:main',
    ]},
)
