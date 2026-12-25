"""Print the drone's live position from PX4 odometry once per second."""
import rclpy
from px4_msgs.msg import VehicleOdometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data

TOPIC = '/fmu/out/vehicle_odometry'


class OdometrySubscriber(Node):
    def __init__(self):
        super().__init__('odometry_subscriber')
        # PX4 publishes best-effort; a reliable subscriber receives nothing.
        self.create_subscription(
            VehicleOdometry, TOPIC, self.on_odometry, qos_profile_sensor_data)
        self.get_logger().info(f'Waiting for {TOPIC}')

    def on_odometry(self, msg):
        x, y, z = msg.position
        self.get_logger().info(
            f'position NED x={x:.2f} y={y:.2f} z={z:.2f} m, t={msg.timestamp} us',
            throttle_duration_sec=1.0)


def main(args=None):
    rclpy.init(args=args)
    node = OdometrySubscriber()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
