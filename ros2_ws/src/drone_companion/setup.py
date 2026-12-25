from setuptools import setup

package_name = 'drone_companion'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages', ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='Developer',
    maintainer_email='user@example.com',
    description='ROS 2 companion computer nodes',
    license='Apache-2.0',
    entry_points={
        'console_scripts': [
            'tree_measurement_node = drone_companion.tree_measurement_node:main',
            'odometry_subscriber = drone_companion.odometry_subscriber:main',
            'odometry_check = drone_companion.odometry_check:main',
            'flight_check = drone_companion.flight_check:main',
        ],
    },
)
