"""A real WebRTC viewer, on this machine, receives the pictures the camera sends."""
import asyncio
import time

import numpy as np
import pytest

pytest.importorskip('cv_bridge')  # needs ROS 2 sourced
pytest.importorskip('aiortc')  # installed by simulation/phase6_build.sh
from aiortc import RTCPeerConnection, RTCSessionDescription  # noqa: E402

from drone_companion.video_node import Full, LOCAL_ONLY, MAX_VIEWERS, Viewers  # noqa: E402

ORANGE = np.full((480, 640, 3), (0, 128, 255), np.uint8)  # blue, green, red


async def watch(viewers, camera='gimbal'):
    """Connect as a browser would; returns the connection and its incoming video track."""
    pc = RTCPeerConnection(LOCAL_ONLY)
    incoming = asyncio.get_running_loop().create_future()
    pc.on('track', lambda track: incoming.set_result(track))
    pc.addTransceiver('video', direction='recvonly')
    await pc.setLocalDescription(await pc.createOffer())
    loop = asyncio.get_running_loop()
    sdp = await loop.run_in_executor(None, viewers.answer, pc.localDescription.sdp, camera)
    await pc.setRemoteDescription(RTCSessionDescription(sdp, 'answer'))
    return pc, await asyncio.wait_for(incoming, 5)


async def feed(viewers, camera, picture, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        viewers.show(camera, picture)
        await asyncio.sleep(0.05)


def test_a_viewer_sees_only_the_camera_it_asked_for_and_is_forgotten_when_it_leaves():
    watched = []
    viewers = Viewers(on_change=lambda cameras: watched.append(set(cameras)))

    async def scenario():
        pc, track = await watch(viewers, 'down')
        assert watched[-1] == {'down'}
        others = asyncio.create_task(feed(viewers, 'gimbal', ORANGE // 4, 8))
        ours = asyncio.create_task(feed(viewers, 'down', ORANGE, 8))
        frame = (await asyncio.wait_for(track.recv(), 8)).to_ndarray(format='bgr24')
        assert frame.shape == (480, 640, 3)
        assert np.abs(frame.mean(axis=(0, 1)) - (0, 128, 255)).max() < 12
        others.cancel()
        ours.cancel()
        await pc.close()
        for _ in range(50):
            if not viewers.viewers:
                break
            await asyncio.sleep(0.1)

    asyncio.run(scenario())
    assert viewers.viewers == []
    assert watched[-1] == set()


def test_one_viewer_too_many_is_refused():
    viewers = Viewers()

    async def scenario():
        connections = [(await watch(viewers))[0] for _ in range(MAX_VIEWERS)]
        with pytest.raises(Full):
            await watch(viewers)
        assert len(viewers.viewers) == MAX_VIEWERS
        for pc in connections:
            await pc.close()

    asyncio.run(scenario())


def test_nonsense_is_refused_and_leaves_nothing_behind():
    viewers = Viewers()
    with pytest.raises(ValueError):
        viewers.answer('not an offer', 'gimbal')
    assert viewers.viewers == []
