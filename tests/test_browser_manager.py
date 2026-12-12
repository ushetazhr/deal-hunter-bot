import pytest

from scrapers.base import AuthExpiredError
from scrapers.browser_manager import BrowserManager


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
