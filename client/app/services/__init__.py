from .network_client import NetworkClient, NetworkClientError

__all__ = [
    "NetworkClient",
    "NetworkClientError",
    "TcpApiService",
]


def __getattr__(name: str):
    if name == "TcpApiService":
        from .tcp_api_service import TcpApiService

        return TcpApiService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
