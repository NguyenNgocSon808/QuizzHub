import ctypes
import socket

from client.app.services.network_client import _transport


def test_c_receive_preserves_partial_and_multiple_lines():
    lib = _transport()
    lib.qh_receive.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                               ctypes.POINTER(ctypes.c_size_t), ctypes.c_int]
    lib.qh_receive.restype = ctypes.c_int
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    handle = lib.qh_open(b"127.0.0.1", listener.getsockname()[1], 1000)
    assert handle
    peer, _ = listener.accept()
    output = ctypes.create_string_buffer(1024)
    size = ctypes.c_size_t()
    try:
        peer.sendall(b'{"type":"EVENT_ROOM_')
        assert lib.qh_receive(handle, output, len(output), ctypes.byref(size), 1000) == 1
        peer.sendall(b'STARTED"}\n{"type":"EVENT_ROOM_ENDED"}\n')
        assert lib.qh_receive(handle, output, len(output), ctypes.byref(size), 1000) == 0
        assert output.raw[:size.value] == b'{"type":"EVENT_ROOM_STARTED"}'
        assert lib.qh_receive(handle, output, len(output), ctypes.byref(size), 0) == 0
        assert output.raw[:size.value] == b'{"type":"EVENT_ROOM_ENDED"}'
        assert lib.qh_receive(handle, output, len(output), ctypes.byref(size), 0) == 1
    finally:
        peer.close()
        listener.close()
        lib.qh_close(handle)
