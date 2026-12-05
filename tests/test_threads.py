import threading
import time

from conftest import GEO
from pyshieldnet.device import DeviceHandler
from pyshieldnet.errors import ETimeout, SncError

PIXELS = (bytes(range(256)) * 2)[: GEO.strips * GEO.leds * 4]


def wait_for(pred, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


def test_many_threads_ping_one_device(same_host_device):
    dev, ctx = same_host_device.dev, same_host_device.ctx
    errors = []

    def worker():
        for _ in range(50):
            try:
                dev.ping()
            except BaseException as e:
                errors.append(e)
                return

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert not any(t.is_alive() for t in threads)
    assert errors == []
    assert ctx._inflight == 0


def test_close_while_threads_call(same_host_device):
    dev, ctx = same_host_device.dev, same_host_device.ctx
    bad = []
    done = threading.Event()

    def worker():
        while not done.is_set():
            try:
                dev.get_status()
            except ValueError:
                break
            except ETimeout:
                pass
            except SncError as e:
                bad.append(e)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    try:
        time.sleep(0.2)
        t0 = time.monotonic()
        ctx.close()
        assert time.monotonic() - t0 < 10
    finally:
        done.set()
        for t in threads:
            t.join(10)
    assert not any(t.is_alive() for t in threads)
    assert bad == []


def test_handler_state_smoke(make_emulator, connect):
    handler = DeviceHandler(GEO)
    emu = make_emulator(handler=handler)
    dev = connect(emu)
    dev.set_mode(1)
    done = threading.Event()

    def pusher():
        for n in range(1, 501):
            if done.is_set():
                break
            try:
                dev.push_frame(n, PIXELS)
            except SncError:
                pass

    t = threading.Thread(target=pusher)
    t.start()
    try:
        last = 0
        while t.is_alive():
            len(handler.frames)
            cur = handler.frame_count
            assert cur >= last
            last = cur
    finally:
        done.set()
        t.join(10)
    assert not t.is_alive()
    assert wait_for(lambda: handler.frame_count > 0, 5)


def test_concurrent_stop(same_host_device):
    dev, emu = same_host_device.dev, same_host_device.emulator
    done = threading.Event()
    errors = []
    barrier = threading.Barrier(2)

    def caller(i):
        while not done.is_set():
            try:
                dev.set_brightness(i % 256)
            except SncError:
                pass

    durs = []

    def stopper():
        try:
            barrier.wait(5)
            t0 = time.monotonic()
            emu.stop()
            durs.append(time.monotonic() - t0)
        except BaseException as e:
            errors.append(e)

    callers = [threading.Thread(target=caller, args=(i,)) for i in range(4)]
    stoppers = [threading.Thread(target=stopper) for _ in range(2)]
    for t in callers:
        t.start()
    time.sleep(0.2)
    for t in stoppers:
        t.start()
    try:
        for t in stoppers:
            t.join(5)
    finally:
        done.set()
        for t in callers:
            t.join(10)
    assert not any(t.is_alive() for t in stoppers + callers)
    assert errors == []
    assert len(durs) == 2 and max(durs) < 5
