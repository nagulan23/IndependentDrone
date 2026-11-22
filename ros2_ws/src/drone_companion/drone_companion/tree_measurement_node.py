import rclpy
from rclpy.node import Node
from sensor_msgs.msg import Image
from std_msgs.msg import String
from cv_bridge import CvBridge
import cv2
import json

class TreeMeasurementNode(Node):
    def __init__(self):
        super().__init__('tree_measurement_node')
        self.get_logger().info('Tree Measurement Companion Node Started')
        self.bridge = CvBridge()
        
        # Subscribe to camera image stream from Gazebo / camera ROS bridge
        self.image_sub = self.create_subscription(
            Image,
            '/camera/image_raw',
            self.image_callback,
            10
        )
        
        # Publisher for processed height telemetry & detection results
        self.result_pub = self.create_publisher(
            String,
            '/companion/tree_measurement',
            10
        )

    def image_callback(self, msg):
        try:
            cv_image = self.bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
            # Mock / OpenCV height measurement logic on target object
            h, w, _ = cv_image.shape
            
            # Simple thresholding / bounding box calculation for demonstration
            measurement_result = {
                "detected": True,
                "target_type": "tree",
                "estimated_height_meters": 12.4,
                "confidence": 0.92,
                "frame_size": {"width": w, "height": h}
            }
            
            res_msg = String()
            res_msg.data = json.dumps(measurement_result)
            self.result_pub.publish(res_msg)
        except Exception as e:
            self.get_logger().error(f'Error processing camera frame: {str(e)}')

def main(args=None):
    rclpy.init(args=args)
    node = TreeMeasurementNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()
