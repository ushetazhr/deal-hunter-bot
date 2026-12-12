import pytest

from scrapers.base import AuthExpiredError
from scrapers.browser_manager import BrowserManager


class _DeadContext:
    """Cached context whose browser already died (TargetClosedError path)."""

    async def new_page(self, **kwargs):
        raise RuntimeError(
            "BrowserContext.new_page: Target page, context or browser has been closed"
        )

    async def close(self) -> None:
        return None


class _LiveContext:
    async def new_page(self, **kwargs):
        return FakePage("<html>live</html>")

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_acquire_page_recreates_dead_context(monkeypatch) -> None:
    launched = []

    async def fake_launch(self):
        launched.append(1)
        return _LiveContext()

    monkeypatch.setattr(BrowserManager, "_launch_context", fake_launch)
    manager = BrowserManager.__new__(BrowserManager)
    manager._context = _DeadContext()
    manager._playwright = object()
    manager._lock = __import__("asyncio").Lock()

    page = await manager.acquire_page()
    assert page.url == "https://example.com/marketplace"
    assert launched == [1]


class FakePage:
    def __init__(self, html: str) -> None:
        self._html = html
        self.url = "https://example.com/marketplace"

    async def inner_text(self, selector: str, timeout: int = 0) -> str:
        return self._html


@pytest.mark.asyncio
async def test_assert_not_login_wall_raises_on_marker() -> None:
    page = FakePage("<html>Please log in to continue</html>")
    with pytest.raises(AuthExpiredError):
        await BrowserManager.assert_not_login_wall(page, "log in")


@pytest.mark.asyncio
async def test_assert_not_login_wall_passes_without_marker() -> None:
    page = FakePage("<html>normal marketplace page</html>")
    await BrowserManager.assert_not_login_wall(page, "log in")
