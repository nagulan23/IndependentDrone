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
            'car_tracker_node = drone_companion.car_tracker_node:main',
            'video_node = drone_companion.video_node:main',
            'search_node = drone_companion.search_node:main',
            'sim_lidar_node = drone_companion.sim_lidar_node:main',
            'supervisor_node = drone_companion.supervisor_node:main',
            'drone_service = drone_companion.drone_service:main',
            'landing_pad_node = drone_companion.landing_pad_node:main',
            'odometry_subscriber = drone_companion.odometry_subscriber:main',
            'odometry_check = drone_companion.odometry_check:main',
            'picture_check = drone_companion.picture_check:main',
            'flight_check = drone_companion.flight_check:main',
        ],
    },
)
