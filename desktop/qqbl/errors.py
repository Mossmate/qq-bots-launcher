"""User-facing error types."""

from __future__ import annotations


class LauncherError(RuntimeError):
    """An error whose message is safe to show locally."""


class ServiceError(LauncherError):
    pass


class ExternalProcessError(ServiceError):
    """The service is running but was not started by this copy of the launcher."""

    def __init__(self, message: str = "这个服务不是由启动器启动的，继续操作前需要确认") -> None:
        super().__init__(message)
        self.requires_confirmation = True


class InstallError(LauncherError):
    pass


class InstallCancelled(InstallError):
    pass


class UpstreamError(LauncherError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class CredentialError(LauncherError):
    pass


class PairingUnavailable(LauncherError):
    pass
