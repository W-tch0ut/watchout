"""ROS2 켜기 · 끄기를 한곳에서 (깊이 카메라 · 차 연결이 같이 쓴다).

    node, stop = ros_node("mobile_arm_xxx")     # 노드 만들고 뒤에서 계속 받기 시작
    ...
    stop()                                      # 이 노드만 정리. 마지막 사용자가 끝나면 ROS2 도 끔

한쪽이 끝날 때 ROS2 전체를 꺼 버리면 다른 쪽(카메라 ↔ 차)도 같이 죽는다 → 사용자 수를 센다.
자동차 Pi 도커(h1-car, ROS2 Humble, 파이썬 3.10) 안에서만 동작. PC 에는 rclpy 가 없다.
"""

import os
import threading

import config

_lock = threading.Lock()
_users = 0


def ros_node(name):
    """ROS2 노드 하나 만들기 → (node, stop 함수)"""
    global _users
    want = str(config.ROS_DOMAIN_ID)
    if os.environ.get("ROS_DOMAIN_ID", want) != want:
        print(
            f"⚠ ROS_DOMAIN_ID 가 {os.environ['ROS_DOMAIN_ID']} (차 프로그램은 {want}) → 토픽이 안 보일 수 있음"
        )
    os.environ.setdefault("ROS_DOMAIN_ID", want)  # rclpy 를 켜기 '전에' 정해야 함
    if config.ROS_LOCALHOST_ONLY:
        os.environ["ROS_LOCALHOST_ONLY"] = "1"  # Pi 안에서만 통신 (와이파이로 안 나감)
    import rclpy
    from rclpy.executors import SingleThreadedExecutor

    with _lock:
        if not rclpy.ok():
            rclpy.init()
        _users += 1
    node = rclpy.create_node(name)
    executor = SingleThreadedExecutor()
    executor.add_node(node)
    threading.Thread(target=executor.spin, daemon=True).start()  # 뒤에서 계속 받기

    def stop():
        global _users
        executor.shutdown()
        node.destroy_node()
        with _lock:
            _users -= 1
            if _users <= 0:
                rclpy.try_shutdown()

    return node, stop
