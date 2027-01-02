"""A suite with Testcontainers."""
import time
import urllib.request

from testcontainers.core.container import DockerContainer

IMAGE = "busybox:swarm-cafe-850f8d5ddea5"

with DockerContainer(IMAGE).with_command("httpd -f -p 80 -h /etc").with_exposed_ports(80) as its:
    address = f"http://{its.get_container_host_ip()}:{its.get_exposed_port(80)}/passwd"
    for left in reversed(range(50)):
        try:
            assert b"root" in urllib.request.urlopen(address, timeout=5).read()
            break
        except OSError:
            if not left:
                raise
            time.sleep(0.2)
print("answered")
